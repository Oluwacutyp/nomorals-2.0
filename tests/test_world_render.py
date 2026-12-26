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
        return TestGalleryPublishAudit()._gallery(**kw)

    def _watch(self, out, packet=None, manifest=None, **kw):
        return world_render(
            action="gallery_audit_watch",
            publish_packet=packet if packet is not None
            else out["publish_packet"],
            gallery_manifest=manifest if manifest is not None
            else out["gallery_manifest"], **kw)

    def test_baseline_no_change_verify_receipt_only(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        first = self._watch(out, gallery_watch_label="drop")
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["delivery"],
                         "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertEqual(first["publish_status"],
                         "not_published")
        second = self._watch(
            out, previous_gallery_watch=first["watch_receipt"],
            gallery_watch_label="drop")
        self.assertEqual(second["event_names"], ["no_change"])
        self.assertEqual(second["previous_hash"],
                         first["watch_hash"])
        verified = world_render(
            action="gallery_audit_watch_verify",
            gallery_watch_receipt=second["watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        self.assertEqual(verified["event_names"], ["no_change"])
        self.assertFalse(verified["published"])
        # Bare prior audit receipt is a baseline snapshot.
        audit = world_render(
            action="gallery_audit",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        third = self._watch(
            out, previous_gallery_watch=audit["audit_receipt"])
        self.assertEqual(third["event_names"], ["no_change"])
        # Watch from a supplied audit receipt alone.
        fourth = world_render(
            action="gallery_audit_watch",
            audit_receipt=audit["audit_receipt"])
        self.assertEqual(fourth["event_names"], ["baseline"])

    def test_new_finding_and_resolved(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        first = self._watch(out)
        manifest = json.loads(json.dumps(
            out["gallery_manifest"]))
        manifest["entries"][0]["width"] = 999
        second = self._watch(
            out, manifest=manifest,
            previous_gallery_watch=first["watch_receipt"])
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            out, previous_gallery_watch=second["watch_receipt"])
        self.assertIn("finding_resolved", third["event_names"])
        verified = world_render(
            action="gallery_audit_watch_verify",
            gallery_watch_receipt=third)
        self.assertTrue(verified["valid"], verified)

    def test_forged_claim_alarms_every_poll(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        packet = json.loads(json.dumps(out["publish_packet"]))
        packet["deployed"] = True
        packet["published"] = True
        packet["publish_status"] = "live"
        core = {k: v for k, v in packet.items()
                if k != "packet_hash"}
        packet["packet_hash"] = kernel._hash(core)
        first = self._watch(out, packet=packet)
        self.assertIn("forged_claim", first["event_names"])
        self.assertIn("baseline", first["event_names"])
        self.assertFalse(first["valid"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        second = self._watch(
            out, packet=packet,
            previous_gallery_watch=first["watch_receipt"])
        self.assertEqual(second["event_names"], ["forged_claim"])

    def test_provision_regression_and_required(self):
        with mock.patch.object(kernel.shutil, "which",
                               return_value=None):
            unprovisioned = self._gallery()
        self.assertEqual(unprovisioned["unavailable_formats"],
                         ["webm", "mp4"])
        # Required format missing at baseline is named.
        first = self._watch(
            unprovisioned,
            gallery_watch_require_formats="webm,gif")
        baseline = next(e for e in first["events"]
                        if e["event"] == "baseline")
        self.assertEqual(
            baseline["missing_required_formats"], ["webm"])
        # Exported -> unavailable regression: baseline over a
        # gif+avi gallery, then a manifest where avi is gone
        # from exported (packet alone re-audited honestly).
        out = self._gallery(gallery_formats=["gif", "avi"])
        if "avi" not in out["exported_formats"]:
            self.skipTest("avi not exported here")
        base = self._watch(out)
        shrunk = self._gallery(gallery_formats=["gif"])
        second = self._watch(
            shrunk,
            previous_gallery_watch=base["watch_receipt"])
        self.assertIn("provision_regression",
                      second["event_names"])
        event = next(e for e in second["events"]
                     if e["event"] == "provision_regression")
        self.assertIn("avi", event["regressed_formats"])
        # Required-but-missing on a later poll alarms too.
        third = self._watch(
            shrunk,
            previous_gallery_watch=base["watch_receipt"],
            gallery_watch_require_formats="avi")
        self.assertIn("provision_regression",
                      third["event_names"])

    def test_rung_down_carries_then_recovered(self):
        out = self._gallery(gallery_formats=["gif", "avi"])
        first = self._watch(out)
        down = world_render(
            action="gallery_audit_watch",
            previous_gallery_watch=first["watch_receipt"])
        self.assertEqual(down["event_names"], ["rung_down"])
        self.assertTrue(down["rung_down"])
        self.assertEqual(down["snapshot"], first["snapshot"])
        verified = world_render(
            action="gallery_audit_watch_verify",
            gallery_watch_receipt=down["watch_receipt"])
        self.assertTrue(verified["valid"], verified)
        back = self._watch(
            out, previous_gallery_watch=down["watch_receipt"])
        self.assertIn("recovered", back["event_names"])
        # Tampered current audit receipt is rung_down.
        audit = world_render(
            action="gallery_audit",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        forged = dict(audit["audit_receipt"], verdict="critical",
                      severity_counts={
                          s: 0 for s in kernel.AUDIT_SEVERITIES})
        down2 = world_render(
            action="gallery_audit_watch", audit_receipt=forged,
            previous_gallery_watch=first["watch_receipt"])
        self.assertEqual(down2["event_names"], ["rung_down"])

    def test_previous_tamper_spec_secret_inapplicable(self):
        out = self._gallery(gallery_formats=["gif"])
        first = self._watch(out)
        forged = dict(first["watch_receipt"],
                      event_names=["no_change"])
        refused = self._watch(
            out, previous_gallery_watch=forged)
        self.assertFalse(refused["ok"])
        self.assertIn("tampered state refused",
                      refused["error"])
        for kw in ({"gallery_watch_label": "x" * 81},
                   {"gallery_watch_finding_severities": "bogus"},
                   {"gallery_watch_require_formats": "mov"},
                   {"gallery_watch_require_formats": "gif,gif"}):
            refused = self._watch(out, **kw)
            self.assertFalse(refused["ok"], kw)
        secret = "token=" + "d" * 24
        refused = self._watch(out, gallery_watch_label=secret)
        self.assertFalse(refused["ok"])
        self.assertNotIn("d" * 24, refused["error"])
        changed = self._watch(
            out, previous_gallery_watch=first["watch_receipt"],
            gallery_watch_require_formats="gif")
        self.assertTrue(changed["spec_changed"])
        for kw in (dict(action="gallery", preset="bouncing",
                        previous_gallery_watch="{}"),
                   dict(action="gallery_audit",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out["gallery_manifest"],
                        gallery_watch_receipt="{}"),
                   dict(action="gallery_audit_watch",
                        publish_packet=out["publish_packet"],
                        gallery_manifest=out["gallery_manifest"],
                        frame_count=4)):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never", refused["error"])
        # Forged deployed on watch verify is a finding.
        bad = dict(first["watch_receipt"], deployed=True)
        core = {k: v for k, v in bad.items()
                if k != "watch_hash"}
        bad["watch_hash"] = kernel._hash(core)
        verified = world_render(
            action="gallery_audit_watch_verify",
            gallery_watch_receipt=bad)
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        for text in ("watch gallery audit",
                     "watch the publish packet audit",
                     "gallery audit watch"):
            self.assertEqual(parse_ask(text)["action"],
                             "gallery_audit_watch", text)
        self.assertEqual(
            parse_ask("verify watch gallery audit")["action"],
            "gallery_audit_watch_verify")
        self.assertEqual(
            parse_ask("audit publish packet")["action"],
            "gallery_audit")
        out = self._gallery(gallery_formats=["gif", "avi"])
        asked = world_render(
            action="ask", text="watch gallery audit",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"])
        self.assertEqual(asked["event_names"], ["baseline"])
        described = world_render(action="describe")
        for action in ("gallery_audit_watch",
                       "gallery_audit_watch_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn("gallery_audit_watch",
                      described["contracts"])
        self.assertIn(
            "forged_claim",
            described["caps"]["gallery_audit_watch_events"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_audit_watch", endpoint)
        self.assertIn(
            'previous_gallery_watch=params.get(',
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
                    "action": "gallery_audit_watch",
                    "publish_packet": out["publish_packet"],
                    "gallery_manifest":
                        out["gallery_manifest"]}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_verify",
                    "gallery_watch_receipt":
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET pure-read: payload POST-only refused; bare GET
        # watch is a named rung_down receipt, publishes nil.
        for query in ({"action": "gallery_audit_watch",
                       "publish_packet": "{}"},
                      {"action": "gallery_audit_watch",
                       "previous_gallery_watch": "{}"},
                      {"action": "gallery_audit_watch_verify",
                       "gallery_watch_receipt": "{}"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 400)
            self.assertIn("POST-only",
                          caught.exception.message)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "gallery_audit_watch"}))
        self.assertEqual(status, 200)
        bare = json.loads(payload)
        self.assertEqual(bare["event_names"], ["rung_down"])
        self.assertFalse(bare["published"])
        # Register parity: MEM_READ, receipt output, JSON strs.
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
        self.assertIn("previous_gallery_watch",
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_receipt",
            captured["metadata"]["graph"]["outputs"])
        watched = captured["func"](
            action="gallery_audit_watch",
            publish_packet=json.dumps(out["publish_packet"]),
            gallery_manifest=json.dumps(
                out["gallery_manifest"]))
        self.assertEqual(watched["event_names"], ["baseline"])
        self.assertFalse(watched["published"])


class TestGalleryAuditWatchDelivery(unittest.TestCase):
    def _watch_receipt(self, **kw):
        out = TestGalleryPublishAudit()._gallery(
            gallery_formats=["gif", "avi"])
        watch = world_render(
            action="gallery_audit_watch",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"], **kw)
        self.assertTrue(watch["ok"], watch)
        return out, watch

    def _policy(self, **kw):
        policy = {"channels": [
            {"channel": "email",
             "target": "ops-team@example.com"},
            {"channel": "chat", "target": "#gallery-alerts"}]}
        policy.update(kw)
        return policy

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action="gallery_audit_watch_delivery",
            gallery_watch_receipt=watch["watch_receipt"], **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        _out, watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed", "planned", "suppressed"])
        self.assertIn("rung_down_no_sender_encode_only",
                      report["receipts"][1]["detail"])
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        self.assertFalse(report["scheduler_claimed"])
        self.assertFalse(report["persistence_claimed"])
        self.assertTrue(report["ack_is_not_fixed"])
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            gallery_watch_delivery_report=report,
            gallery_watch_receipt=watch["watch_receipt"],
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        _out, watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(
            suppressed["outcome_counts"], {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        _out, watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertFalse(report["partial_delivery"])
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertTrue(ack["proof"]["handed_off"])
        self.assertTrue(ack["proof"]["received"])
        self.assertTrue(ack["live"])
        # Sender alone sees the raw target; report masks it.
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            gallery_watch_delivery_report=
            report["delivery_report"])
        self.assertTrue(verified["valid"], verified)
        # Caller-owned prior: acked envelopes never re-sent.
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        self.assertEqual(again["prior_receipts"], 6)

    def test_fixture_never_live_and_live_claim_refused(self):
        _out, watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        self.assertTrue(all(
            not r["live"] for r in fixture["receipts"]))
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(forged["live_acks"], 0)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))

    def test_retry_backoff_clock_then_ack_and_dead_letter(self):
        _out, watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=30),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(len(report["retry_plan"]), 1)
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         30)
        self.assertEqual(
            report["retry_plan"][0]["retry_at_epoch"],
            1_700_000_030)
        self.assertIn("nacked",
                      [r["status"] for r in report["receipts"]])
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=5),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(
            [r["backoff_s"] for r in dead["retry_plan"]],
            [5, 5])

    def test_cooldown_suppressed_and_partial_named(self):
        _out, watch = self._watch_receipt()
        first = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                cooldown_s=600),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        # A different watch (new label) inside cooldown:
        # dedupe key differs, cooldown key suppresses.
        _out2, watch2 = self._watch_receipt(
            gallery_watch_label="second")
        calls = []
        cooled = self._deliver(
            watch2,
            gallery_watch_delivery_policy=self._policy(
                cooldown_s=600),
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_300)
        self.assertEqual(calls, [])
        self.assertIn("cooldown",
                      cooled["receipts"][-1]["detail"])
        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked"
                if e["channel"] == "email" else "failed",
                "evidence_label": "live"})
        self.assertTrue(partial["partial_delivery"])
        self.assertEqual(partial["outcome_counts"],
                         {"acked": 1, "dead_letter": 1})

    def test_secret_channel_target_tamper_no_change_quiet(self):
        out, watch = self._watch_receipt()
        secret = "token=" + "s" * 24
        refused = self._deliver(
            watch, gallery_watch_delivery_policy={
                "channels": [{"channel": "webhook",
                              "target": "https://hooks."
                              "example.com/" + secret}]})
        self.assertFalse(refused["ok"])
        self.assertNotIn("s" * 24, refused["error"])
        for policy in (
                {"channels": [{"channel": "sms",
                               "target": "+15551234567"}]},
                {"channels": [{"channel": "email",
                               "target": "not-an-email"}]},
                {"channels": [{"channel": "log",
                               "target": "/home/ops/x"}]},
                {"channels": [{"channel": "chat",
                               "target": "#ok-room",
                               "bogus": 1}]},
                {"channels": [], "min_severity": "low"},
                self._policy(max_attempts=99),
                self._policy(cooldown_s=-1),
                self._policy(fixture="yes")):
            refused = self._deliver(
                watch, gallery_watch_delivery_policy=policy)
            self.assertFalse(refused["ok"], policy)
        tampered = dict(watch["watch_receipt"],
                        event_names=["forged_claim"])
        refused = world_render(
            action="gallery_audit_watch_delivery",
            gallery_watch_receipt=tampered,
            gallery_watch_delivery_policy=self._policy())
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])
        second = world_render(
            action="gallery_audit_watch",
            publish_packet=out["publish_packet"],
            gallery_manifest=out["gallery_manifest"],
            previous_gallery_watch=watch["watch_receipt"])
        self.assertEqual(second["event_names"], ["no_change"])
        quiet = self._deliver(second)
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(
            quiet["decisions"][0]["decision"],
            "quiet_no_change_no_delivery")
        self.assertEqual(quiet["receipts"], [])

    def test_proof_levels_distinct_sender_errors_named(self):
        _out, watch = self._watch_receipt()
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch,
                gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(
                report["outcomes"][0]["proof_level"], level)
            self.assertEqual(report["live_acks"], 0)

        def boom(envelope):
            raise RuntimeError("token=" + "x" * 24)

        failed = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=boom)
        self.assertEqual(failed["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("sender_exception:RuntimeError",
                      json.dumps(failed["receipts"]))
        self.assertNotIn("x" * 24, json.dumps(failed))
        invalid = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {"status": "sent"})
        self.assertIn("sender_result_invalid",
                      json.dumps(invalid["receipts"]))

    def test_verify_tamper_findings(self):
        _out, watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        bad = json.loads(json.dumps(
            report["delivery_report"]))
        bad["deployed"] = True
        core = {k: v for k, v in bad.items()
                if k != "report_hash"}
        bad["report_hash"] = kernel._hash(core)
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            gallery_watch_delivery_report=bad)
        self.assertFalse(verified["valid"])
        self.assertIn("deployed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["deployed"])
        bad2 = json.loads(json.dumps(
            report["delivery_report"]))
        bad2["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action="gallery_audit_watch_delivery_verify",
            gallery_watch_delivery_report=bad2)
        self.assertFalse(verified["valid"])
        self.assertIn("report_hash_mismatch",
                      verified["findings"])
        self.assertIn("outcome_counts_mismatch",
                      verified["findings"])

    def test_plain_describe_register_endpoint(self):
        for text in ("deliver gallery audit watch",
                     "send gallery audit watch delivery",
                     "notify watch gallery audit",
                     "do not deliver gallery audit watch"):
            self.assertEqual(
                parse_ask(text)["action"],
                "gallery_audit_watch_delivery", text)
        self.assertEqual(
            parse_ask("verify gallery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_verify")
        self.assertEqual(parse_ask("watch gallery audit")
                         ["action"], "gallery_audit_watch")
        _out, watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery audit watch",
            gallery_watch_receipt=watch["watch_receipt"],
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        described = world_render(action="describe")
        for action in ("gallery_audit_watch_delivery",
                       "gallery_audit_watch_delivery_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn("gallery_audit_watch_delivery",
                      described["contracts"])
        self.assertIn(
            "webhook",
            described["caps"]
            ["gallery_watch_delivery_channels"])
        # Inapplicable params refused named.
        for kw in (dict(action="gallery", preset="bouncing",
                        gallery_watch_delivery_policy="{}"),
                   dict(action="gallery_audit_watch",
                        gallery_watch_delivery_report="{}"),
                   dict(action="gallery_audit_watch_delivery",
                        gallery_watch_receipt=
                        watch["watch_receipt"],
                        gallery_watch_delivery_policy=
                        self._policy(), frame_count=4)):
            refused = world_render(**kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused, never", refused["error"])
        import pathlib
        endpoint = pathlib.Path(
            "nomorals/api/devon_endpoints.py").read_text()
        self.assertIn("gallery_audit_watch_delivery",
                      endpoint)
        self.assertIn("encode-only", endpoint)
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
                    "action": "gallery_audit_watch_delivery",
                    "gallery_watch_receipt":
                        watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_verify",
                    "gallery_watch_delivery_report":
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words; payload
        # fields POST-only; authorize truthy string refused.
        for query in (
                {"action": "gallery_audit_watch_delivery"},
                {"action": "GALLERY_AUDIT_WATCH_DELIVERY"},
                {"action": "Gallery_Audit_Watch_Delivery"},
                {"action": "ask",
                 "text": "deliver gallery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action":
                        "gallery_audit_watch_delivery_verify",
                        "gallery_watch_delivery_report": "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_delivery",
                    "gallery_watch_receipt":
                        watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)
        # Register parity: MEDIA delivery, MEM_READ verify.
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"]
            ["gallery_audit_watch_delivery"].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"]
            ["gallery_audit_watch_delivery_verify"].name,
            "MEM_READ")
        self.assertIn("gallery_watch_delivery_policy",
                      captured["parameters"])
        self.assertIn(
            "render.gallery_audit_watch_delivery_receipt",
            captured["metadata"]["graph"]["outputs"])
        delivered = captured["func"](
            action="gallery_audit_watch_delivery",
            gallery_watch_receipt=json.dumps(
                watch["watch_receipt"]),
            gallery_watch_delivery_policy=json.dumps(
                self._policy()),
            gallery_watch_delivery_authorize="true")
        self.assertTrue(delivered["ok"], delivered)
        self.assertTrue(delivered["encode_only"])
        self.assertFalse(delivered["published"])


class TestGalleryAuditWatchDeliveryAudit(unittest.TestCase):
    """Read-only delivery audit successor on #171."""

    def _base(self):
        return TestGalleryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        _out, watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit",
            gallery_watch_delivery_report=report, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["findings"], [])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action="gallery_audit_watch_delivery_"
                   "audit_verify",
            gallery_watch_delivery_audit_receipt=audit,
            gallery_watch_delivery_report=report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            gallery_watch_receipt=watch["watch_receipt"],
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            gallery_watch_receipt=watch["watch_receipt"],
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_fixture_as_live_critical(self):
        base, _watch, report = self._report(
            fixture=True)
        # Fixture policy + live sender label is refused at
        # delivery; forge the claim into the report instead.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        # Drop the final receipt of the first envelope and
        # re-chain honestly is impossible without the
        # sender; the audit must name chain + completeness.
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        _out, watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        # Duplicate acked: replay the same delivery with the
        # first report as prior is suppressed, so forge a
        # second acked receipt by re-delivering without
        # prior and auditing the concatenated claim.
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        # Attempts were 1; claim a bound below the receipts
        # by inflating an attempt number in a copy whose
        # chain then breaks -- audit names it either way.
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_verify_refuses_closed_vocabulary_forgery(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        for mutate in (
                lambda a: a.update(clean=False),
                lambda a: a.update(deployed=True),
                lambda a: a["findings"].append({
                    "code": "made_up_finding",
                    "severity": "low",
                    "envelope_hash": None,
                    "channel": None}),
                lambda a: a.update(
                    severity_counts={"critical": 9})):
            forged = json.loads(json.dumps(
                audit["audit_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "audit_hash"}
            forged["audit_hash"] = _hash(core)
            verified = world_render(
                action="gallery_audit_watch_delivery_"
                       "audit_verify",
                gallery_watch_delivery_audit_receipt=forged)
            self.assertFalse(verified["valid"], forged)
        refused = world_render(
            action="gallery_audit_watch_delivery_audit")
        self.assertFalse(refused["ok"])

    def test_plain_describe_register_endpoint(self):
        self.assertEqual(
            parse_ask("audit gallery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("verify gallery audit watch "
                      "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_verify")
        self.assertEqual(
            parse_ask("verify gallery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_verify")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit",
                "gallery_audit_watch_delivery_audit_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"]
            ["gallery_watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery audit watch delivery",
            gallery_watch_delivery_report=report)
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        # Inapplicable audit receipt refused named.
        refused = world_render(
            action="gallery_audit_watch_delivery_audit",
            gallery_watch_delivery_report=report,
            gallery_watch_delivery_audit_receipt={})
        self.assertFalse(refused["ok"])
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
                        "gallery_audit_watch_delivery_audit",
                    "gallery_watch_delivery_report":
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": "gallery_audit_watch_"
                              "delivery_audit_verify",
                    "gallery_watch_delivery_audit_receipt":
                        audit["audit_receipt"],
                    "gallery_watch_delivery_report":
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # Report/audit-receipt payloads POST-only on GET.
        for field in ("gallery_watch_delivery_report",
                      "gallery_watch_delivery_"
                      "audit_receipt"):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {
                        "action": "gallery_audit_watch_"
                                  "delivery_audit",
                        field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)

class TestGalleryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Delivery audit-watch successor stacked on #183."""

    def _base(self):
        return TestGalleryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action="gallery_audit_watch_delivery_audit_watch",
            gallery_watch_delivery_audit_receipt=audit,
            gallery_watch_delivery_report=report, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_verify",
            gallery_delivery_audit_watch_receipt=second)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["published"])
        # Previous may also be the delivery-audit receipt.
        third = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=audit)
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=rung)
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        second = self._watch(
            dirty,
            previous_gallery_delivery_audit_watch=first,
            gallery_delivery_audit_watch_finding_severities=
            "critical,high,medium")
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean,
            previous_gallery_delivery_audit_watch=second,
            gallery_delivery_audit_watch_finding_severities=
            "critical,high,medium")
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(
            dead,
            previous_gallery_delivery_audit_watch=first)
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        # Sealed thresholds above the observed change stay
        # quiet on those events.
        third = self._watch(
            dead,
            previous_gallery_delivery_audit_watch=second,
            gallery_delivery_audit_watch_dead_letter_growth=
            100,
            gallery_delivery_audit_watch_ack_rate_drop=1.0)
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        # Ack-rate floor alarms even without a previous poll
        # comparison beyond baseline semantics: floor breach
        # on a compared poll.
        fourth = self._watch(
            dead,
            previous_gallery_delivery_audit_watch=first,
            gallery_delivery_audit_watch_ack_rate_floor=0.5,
            gallery_delivery_audit_watch_ack_rate_drop=1.0,
            gallery_delivery_audit_watch_dead_letter_growth=
            100)
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=first)
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=tampered)
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(
            audit,
            previous_gallery_delivery_audit_watch=forged)
        self.assertFalse(refused["ok"])
        # Tampered current audit is a rung-down, never a
        # compared poll.
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {"gallery_delivery_audit_watch_ack_rate_floor":
                 1.5},
                {"gallery_delivery_audit_watch_ack_rate_drop":
                 True},
                {"gallery_delivery_audit_watch_dead_letter_"
                 "growth": 0},
                {"gallery_delivery_audit_watch_dead_letter_"
                 "growth": "2"},
                {"gallery_delivery_audit_watch_finding_"
                 "severities": "critical,critical"},
                {"gallery_delivery_audit_watch_label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit,
            gallery_delivery_audit_watch_label="nightly")
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action="gallery_audit_watch_delivery_"
                       "audit_watch_verify",
                gallery_delivery_audit_watch_receipt=forged)
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask("watch gallery delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("verify watch gallery delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_verify")
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask("audit gallery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("verify gallery audit watch "
                      "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_verify")
        self.assertEqual(
            parse_ask("deliver gallery audit watch")
            ["action"],
            "gallery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_watch",
                "gallery_audit_watch_delivery_audit_"
                "watch_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit",
            gallery_watch_delivery_audit_receipt=audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit",
            gallery_delivery_audit_watch_receipt={})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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

        # GET pure-read: no payload is a named rung-down
        # receipt, never a publish or a send.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch"}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        # Plain-word watch on GET is not a delivery attempt.
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch",
                    "gallery_watch_delivery_audit_receipt":
                        audit["audit_receipt"],
                    "gallery_delivery_audit_watch_label":
                        "nightly",
                    "gallery_delivery_audit_watch_"
                    "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_verify",
                    "gallery_delivery_audit_watch_receipt":
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # Previous/watch-receipt payloads POST-only on GET.
        for field in (
                "previous_gallery_delivery_audit_watch",
                "gallery_delivery_audit_watch_receipt",
                "gallery_watch_delivery_audit_receipt"):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {
                        "action":
                            "gallery_audit_watch_delivery_"
                            "audit_watch",
                        field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Audit-watch delivery successor stacked on #197."""

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery",
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"], **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_verify",
            gallery_delivery_audit_watch_delivery_report=
            report,
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"],
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_refused(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit,
            previous_gallery_delivery_audit_watch=first)
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery",
            gallery_delivery_audit_watch_receipt=tampered,
            gallery_watch_delivery_policy=self._policy())
        self.assertFalse(refused["ok"])
        self.assertIn("does not re-derive", refused["error"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertTrue(ack["proof"]["handed_off"])
        self.assertTrue(ack["proof"]["received"])
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        self.assertEqual(again["prior_receipts"], 6)

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action="gallery_audit_watch_delivery_audit_"
                       "watch_delivery_verify",
                gallery_delivery_audit_watch_delivery_report=
                rep, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"],
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery")
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_verify")
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask("watch gallery delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("deliver gallery audit watch")
            ["action"], "gallery_audit_watch_delivery")
        self.assertEqual(
            parse_ask("audit gallery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery",
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_verify"):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_"
                "event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch",
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"],
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch",
            gallery_delivery_audit_watch_delivery_report={})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery"].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                "gallery_audit_watch_delivery_audit_"
                "watch_delivery_verify"].name, "MEM_READ")
        self.assertIn(
            "gallery_delivery_audit_watch_delivery_report",
            captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery",
                    "gallery_delivery_audit_watch_receipt":
                        watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_verify",
                    "gallery_delivery_audit_watch_"
                    "delivery_report":
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action":
                 "gallery_audit_watch_delivery_audit_"
                 "watch_delivery"},
                {"action":
                 "GALLERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                 "WATCH_DELIVERY"},
                {"action": "ask",
                 "text":
                 "deliver gallery delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery_verify",
                    "gallery_delivery_audit_watch_"
                    "delivery_report": "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action":
                        "gallery_audit_watch_delivery_"
                        "audit_watch_delivery",
                    "gallery_delivery_audit_watch_receipt":
                        watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)






class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Delivery audit successor stacked on #205."""

    AUDIT = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_verify")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            gallery_delivery_audit_watch_delivery_report=
            report, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            gallery_delivery_audit_watch_delivery_audit_receipt=
            audit,
            gallery_delivery_audit_watch_delivery_report=
            report)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"],
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            gallery_delivery_audit_watch_receipt=
            watch["watch_receipt"],
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit "
                "watch delivery")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery",
            gallery_delivery_audit_watch_delivery_report=
            report)
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            gallery_delivery_audit_watch_delivery_report=
            report,
            gallery_delivery_audit_watch_delivery_audit_receipt=
            {})
        self.assertFalse(refused["ok"])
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
                    "gallery_delivery_audit_watch_"
                    "delivery_report":
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        # GET pure-read: audit action itself is a read;
        # without payload it refuses named, never 405s
        # as a delivery, and payloads stay POST-only.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (
                "gallery_delivery_audit_watch_"
                "delivery_report",
                "gallery_delivery_audit_watch_"
                "delivery_audit_receipt"):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        # Plain-word audit on GET is not a delivery 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery "
                                "audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Delivery audit-watch successor stacked on #221."""

    WATCH = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_"
            "delivery_audit_watch")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            gallery_delivery_audit_watch_delivery_audit_receipt=
            audit,
            gallery_delivery_audit_watch_delivery_report=
            report, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            gallery_delivery_audit_watch_delivery_audit_watch_receipt=
            second)
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = (
            "gallery_delivery_audit_watch_delivery_"
            "audit_watch_finding_severities")
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        prefix = ("gallery_delivery_audit_watch_delivery_"
                  "audit_watch_")
        third = self._watch(
            dead, **{self.PREV: second,
                     prefix + "dead_letter_growth": 100,
                     prefix + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     prefix + "ack_rate_floor": 0.5,
                     prefix + "ack_rate_drop": 1.0,
                     prefix + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        prefix = ("gallery_delivery_audit_watch_delivery_"
                  "audit_watch_")
        for kw in (
                {prefix + "ack_rate_floor": 1.5},
                {prefix + "ack_rate_drop": True},
                {prefix + "dead_letter_growth": 0},
                {prefix + "dead_letter_growth": "2"},
                {prefix + "finding_severities":
                 "critical,critical"},
                {prefix + "label": "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{prefix + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                gallery_delivery_audit_watch_delivery_audit_watch_receipt=
                forged)
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit")["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit "
                "watch delivery audit")["action"],
            self.VERIFY)
        self.assertEqual(
            parse_ask("watch gallery delivery audit")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        self.assertEqual(
            parse_ask("deliver gallery delivery audit "
                      "watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit",
            gallery_delivery_audit_watch_delivery_audit_receipt=
            audit)
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit",
            gallery_delivery_audit_watch_delivery_audit_watch_receipt=
            {})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit "
                            "watch delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    "gallery_delivery_audit_watch_"
                    "delivery_audit_receipt":
                        audit["audit_receipt"],
                    "gallery_delivery_audit_watch_"
                    "delivery_audit_watch_label":
                        "nightly",
                    "gallery_delivery_audit_watch_"
                    "delivery_audit_watch_ack_rate_drop":
                        0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    "gallery_delivery_audit_watch_"
                    "delivery_audit_watch_receipt":
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (
                self.PREV,
                "gallery_delivery_audit_watch_delivery_"
                "audit_watch_receipt",
                "gallery_delivery_audit_watch_delivery_"
                "audit_receipt"):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)



class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery audit-watch delivery successor stacked on #235."""

    DELIVER = ("gallery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch "
                "delivery audit watch delivery")["action"],
            self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit "
                         "watch delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Delivery audit-watch delivery audit stacked on #244."""

    AUDIT = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit "
                "watch delivery audit watch delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery "
                                "audit watch delivery "
                                "audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Delivery audit-watch successor stacked on #263."""

    WATCH = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                     "audit_watch_delivery_audit_watch_"
                     "receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit "
                "watch delivery audit watch delivery "
                "audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit watch delivery audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit "
                            "watch delivery audit watch "
                            "delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)



class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Delivery audit-watch delivery audit-watch delivery audit stacked on #290."""

    AUDIT = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit "
                "watch delivery audit watch delivery "
                "audit watch delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery "
                                "audit watch delivery "
                                "audit watch delivery "
                                "audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Delivery audit-watch successor stacked on #305."""

    WATCH = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                     "audit_watch_delivery_audit_watch_"
                     "delivery_audit_watch_receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit "
                            "watch delivery audit watch "
                            "delivery audit watch delivery "
                            "audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


if __name__ == "__main__":
    unittest.main()


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery audit-watch delivery audit-watch
    delivery successor stacked on #274."""

    DELIVER = ("gallery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery")["action"],
            self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery")
            ["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_event_"
                "severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery audit-watch delivery audit-watch
    delivery audit-watch delivery successor
    stacked on #319."""

    DELIVER = ("gallery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch")
            ["action"], self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery")["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "audit watch delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    """Delivery audit-watch delivery audit-watch delivery audit-watch delivery audit stacked on #335."""

    AUDIT = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_"
             "delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery "
                                "audit watch delivery "
                                "audit watch delivery "
                                "audit watch delivery "
                                "audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_"
                    "watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    """Delivery audit-watch successor stacked on #343."""

    WATCH = ("gallery_audit_watch_delivery_audit_"
             "watch_delivery_audit_watch_delivery_"
             "audit_watch_delivery_audit_watch_"
             "delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_"
            "delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                     "audit_watch_delivery_audit_watch_"
                     "delivery_audit_watch_delivery_"
                     "audit_watch_receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_"
              "audit_watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit watch delivery "
                "audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit "
                "watch delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery audit "
                "watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch "
                 "delivery audit watch delivery audit "
                 "watch delivery audit watch delivery "
                 "audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit "
                            "watch delivery audit watch "
                            "delivery audit watch delivery "
                            "audit watch delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    """Delivery audit-watch delivery audit-watch
    delivery audit-watch delivery audit-watch
    delivery successor stacked on #368."""

    DELIVER = ("gallery_audit_watch_delivery_audit_"
               "watch_delivery_audit_watch_delivery_"
               "audit_watch_delivery_audit_watch_"
               "delivery_audit_watch_delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_"
              "watch_delivery_audit_watch_delivery_"
              "audit_watch_delivery_audit_watch_"
              "delivery_audit_watch_delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_delivery_"
                    "audit_watch_delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit watch delivery")
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery "
                "audit watch delivery audit watch "
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_"
                "delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_"
                "delivery_event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch "
                 "delivery audit watch delivery "
                 "audit watch delivery audit watch "
                 "delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_"
                   "watch_delivery_audit_watch_"
                   "delivery_audit_watch_delivery_"
                   "audit_watch_delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch delivery " \
    "audit-watch delivery audit-watch delivery audit " \
    "stacked on #387."

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch "
                "delivery audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch delivery audit " \
                                "watch delivery audit watch delivery audit watch " \
                                "delivery audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #405."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "verify")
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch_receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit " \
                            "watch delivery audit watch delivery audit watch " \
                            "delivery audit watch delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch\n    " \
    "delivery audit-watch delivery audit-watch\n    " \
    "delivery successor stacked on #419."

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery")
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_event_" \
                "severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit " \
                         "watch delivery audit watch delivery audit watch " \
                         "delivery audit watch delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch delivery " \
    "audit-watch delivery audit-watch delivery audit-" \
    "watch delivery audit stacked on #440."

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch delivery audit " \
                                "watch delivery audit watch delivery audit watch " \
                                "delivery audit watch delivery audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #452."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery " \
                 "audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit " \
                            "watch delivery audit watch delivery audit watch " \
                            "delivery audit watch delivery audit watch delivery " \
                            "audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch\n    " \
    "delivery audit-watch delivery audit-watch\n    " \
    "delivery successor stacked on #461."

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery")
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery " \
                 "audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit " \
                         "watch delivery audit watch delivery audit watch " \
                         "delivery audit watch delivery audit watch delivery " \
                         "audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch delivery " \
    "audit-watch delivery audit-watch delivery audit-" \
    "watch delivery audit-watch delivery audit stacked on " \
    "#480."

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery " \
                 "audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch delivery audit " \
                                "watch delivery audit watch delivery audit watch " \
                                "delivery audit watch delivery audit watch delivery " \
                                "audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery"}))
        self.assertEqual(caught.exception.status, 405)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #494."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
             "audit_watch_delivery_audit_watch_delivery_audit_" \
             "watch_delivery_audit_watch_delivery_audit_watch_" \
             "delivery_audit_watch_delivery_audit_watch")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_verify")
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_report")
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                     "delivery_audit_watch_delivery_audit_watch_delivery_" \
                     "audit_watch_delivery_audit_watch_delivery_audit_" \
                     "watch_delivery_audit_watch_receipt")
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit"
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery " \
                "audit watch delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit")["action"], self.VERIFY)
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery"
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_events"])
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery " \
                 "audit watch delivery audit",
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit",
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit " \
                            "watch delivery audit watch delivery audit watch " \
                            "delivery audit watch delivery audit watch delivery " \
                            "audit watch delivery audit"}))
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch\n    " \
    "delivery audit-watch delivery audit-watch\n    " \
    "delivery successor stacked on #502."

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
               "audit_watch_delivery_audit_watch_delivery_audit_" \
               "watch_delivery_audit_watch_delivery_audit_watch_" \
               "delivery_audit_watch_delivery_audit_watch_delivery")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_" \
              "audit_watch_delivery_audit_watch_delivery_audit_" \
              "watch_delivery_audit_watch_delivery_audit_watch_" \
              "delivery_audit_watch_delivery_audit_watch_delivery_" \
              "verify")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_receipt")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_" \
                    "delivery_audit_watch_delivery_audit_watch_delivery_" \
                    "audit_watch_delivery_audit_watch_delivery_audit_" \
                    "watch_delivery_audit_watch_delivery_report")

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit watch delivery")
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch")
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery")
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit " \
                "watch delivery audit watch delivery audit watch " \
                "delivery audit watch delivery audit watch delivery " \
                "audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit " \
                 "watch delivery audit watch delivery audit watch " \
                 "delivery audit watch delivery audit watch delivery " \
                 "audit watch delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_" \
                   "audit_watch_delivery_audit_watch_delivery_audit_" \
                   "watch_delivery_audit_watch_delivery_audit_watch_" \
                   "delivery_audit_watch_delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit " \
                         "watch delivery audit watch delivery audit watch " \
                         "delivery audit watch delivery audit watch delivery " \
                         "audit watch delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch " \
        "delivery audit-watch delivery audit-watch " \
        "delivery audit-watch delivery audit-watch " \
        "delivery audit stacked on #511."

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit")
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_watch_d" \
        "elivery_audit_watch_delivery_audit_verify")
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_report")
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_receipt")
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_delivery_audit_watch_delivery_audi" \
        "t_watch_receipt")

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch deliver" \
                    "y audit watch delivery audit watch deliver" \
                    "y audit watch delivery audit watch deliver" \
                    "y audit watch delivery audit watch deliver" \
                    "y audit watch delivery"
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch " \
                    "delivery audit watch delivery audit watch " \
                    "delivery audit watch delivery audit watch " \
                    "delivery audit watch delivery audit watch " \
                    "delivery audit watch delivery"
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audi" \
                    "t_watch_delivery_audit_watch_delivery_audi" \
                    "t_watch_delivery_audit_watch_delivery_audi" \
                    "t_watch_delivery_audit_watch_delivery_audi" \
                    "t_watch_delivery_audit_findings"])
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch deliver" \
                "y audit watch delivery audit watch deliver" \
                "y audit watch delivery audit watch deliver" \
                "y audit watch delivery audit watch deliver" \
                "y audit watch delivery",
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch deliver" \
                            "y audit watch delivery audit watch deliver" \
                            "y audit watch delivery audit watch deliver" \
                            "y audit watch delivery audit watch deliver" \
                            "y audit watch delivery"}))
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"}))
        self.assertEqual(caught.exception.status, 405)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #538."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()  # noqa: E501

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"  # noqa: E501
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"], self.VERIFY)  # noqa: E501
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events"])  # noqa: E501
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",  # noqa: E501
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch\n    delivery audit-watch delivery audit-watch\n    delivery successor stacked on #574."  # noqa: E501

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDeliveryAuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")  # noqa: E501
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")  # noqa: E501
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_event_severity"])  # noqa: E501
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",  # noqa: E501
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch"}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit stacked on #620."  # noqa: E501

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()  # noqa: E501

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings"])  # noqa: E501
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",  # noqa: E501
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"}))  # noqa: E501
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"}))  # noqa: E501
        self.assertEqual(caught.exception.status, 405)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #626."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()  # noqa: E501

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"  # noqa: E501
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"], self.VERIFY)  # noqa: E501
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events"])  # noqa: E501
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",  # noqa: E501
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch\n    delivery audit-watch delivery audit-watch\n    delivery successor stacked on #645."  # noqa: E501

    DELIVER = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify")  # noqa: E501
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._policy(**kw)  # noqa: E501

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")  # noqa: E501
            ["action"], self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")  # noqa: E501
            ["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_event_severity"])  # noqa: E501
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",  # noqa: E501
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",  # noqa: E501
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch"}):  # noqa: E501
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit stacked on #662."  # noqa: E501

    AUDIT = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501
    WATCH_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()  # noqa: E501

    def _report(self, sender_status="acked", **policy_kw):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch,
            gallery_watch_delivery_policy=base._policy(
                **policy_kw),
            gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=lambda e: {
                "status": sender_status,
                "evidence_label": "live",
                "provider_ref": "p-1"})
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, **kw):
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    @staticmethod
    def _codes(audit):
        return [f["code"] for f in audit["findings"]]

    @staticmethod
    def _rehash(report):
        core = {k: v for k, v in report.items()
                if k not in ("report_hash", "ok", "digest",
                             "delivery_report")}
        report["report_hash"] = _hash(core)
        return report

    def test_clean_audit_receipt_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        self.assertTrue(audit["ok"], audit)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_rederives_with_watch_and_policy(self):
        base, watch, report = self._report()
        audit = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertTrue(audit["rederived_envelopes"])
        other = base._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = self._audit(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertIn("envelopes_do_not_rederive",
                      self._codes(bad))
        tampered_watch = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered_watch["snapshot"]["clean"] = False
        bad2 = self._audit(
            report,
            **{self.WATCH_PARAM: tampered_watch},
            gallery_watch_delivery_policy=base._policy())
        self.assertIn("rederive_inputs_refused",
                      self._codes(bad2))

    def test_encode_only_report_clean(self):
        base = self._base()
        watch = base._watch_receipt()
        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["encode_only"])
        audit = self._audit(report)
        self.assertTrue(audit["clean"], audit["findings"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["encode_only"] = False
        bad = self._audit(self._rehash(forged))
        self.assertIn("encode_only_mismatch",
                      self._codes(bad))
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["sender_called"] = True
        bad2 = self._audit(self._rehash(forged2))
        self.assertIn("sender_called_mismatch",
                      self._codes(bad2))
        forged3 = json.loads(json.dumps(
            report["delivery_report"]))
        forged3["policy"]["cooldown_s"] = 999
        bad3 = self._audit(self._rehash(forged3))
        self.assertIn("policy_spec_seal_mismatch",
                      self._codes(bad3))

    def test_fixture_as_live_critical(self):
        _base, _watch, report = self._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        forged["outcomes"][0]["final_status"] = "acked"
        audit = self._audit(self._rehash(forged))
        self.assertIn("fixture_as_live", self._codes(audit))
        finding = [f for f in audit["findings"]
                   if f["code"] == "fixture_as_live"][0]
        self.assertEqual(finding["severity"], "critical")
        self.assertFalse(audit["clean"])

    def test_forged_claims_critical(self):
        _base, _watch, report = self._report()
        for field, code in (
                ("deployed", "deployed_claim_forged"),
                ("published", "published_claim_forged"),
                ("external_send_claimed",
                 "external_send_claim_forged"),
                ("live_delivery_claimed",
                 "live_delivery_claim_forged"),
                ("scheduler_claimed",
                 "scheduler_claim_forged"),
                ("persistence_claimed",
                 "persistence_claim_forged")):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            forged[field] = True
            audit = self._audit(self._rehash(forged))
            self.assertIn(code, self._codes(audit), field)
            finding = [f for f in audit["findings"]
                       if f["code"] == code][0]
            self.assertEqual(finding["severity"],
                             "critical")
            self.assertFalse(audit["deployed"])
            self.assertFalse(audit["published"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["ack_is_not_fixed"] = False
        audit = self._audit(self._rehash(forged))
        self.assertIn("ack_counted_as_fixed",
                      self._codes(audit))

    def test_secret_path_no_echo_raw_target(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["target"] = \
            "ops-team@example.com"
        forged["note"] = "token=" + "e" * 24
        audit = self._audit(self._rehash(forged))
        self.assertIn("raw_target_in_report",
                      self._codes(audit))
        self.assertIn("secret_or_path_present",
                      self._codes(audit))
        blob = json.dumps(audit)
        self.assertNotIn("e" * 24, blob)
        self.assertNotIn("ops-team@example.com", blob)

    def test_completeness_missing_receipts(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"] = forged["receipts"][:-1]
        audit = self._audit(self._rehash(forged))
        codes = self._codes(audit)
        self.assertTrue(
            "missing_final_receipt" in codes
            or "chain_head_mismatch" in codes, codes)
        forged2 = json.loads(json.dumps(
            report["delivery_report"]))
        forged2["outcomes"] = forged2["outcomes"][:-1]
        audit2 = self._audit(self._rehash(forged2))
        self.assertIn("missing_final_receipt",
                      self._codes(audit2))

    def test_partial_and_incomplete_named(self):
        base = self._base()
        watch = base._watch_receipt()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = base._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_clock=lambda: 1_700_000_000,
            delivery_sender=mixed)
        self.assertTrue(report["partial_delivery"])
        audit = self._audit(report)
        self.assertIn("partial_delivery",
                      self._codes(audit))
        dead = self._report(sender_status="failed")[2]
        audit_dead = self._audit(dead)
        self.assertIn("incomplete_delivery",
                      self._codes(audit_dead))

    def test_dedupe_cooldown_retry_bounds(self):
        _base, _watch, report = self._report(
            cooldown_s=3600, max_attempts=2)
        audit = self._audit(report)
        self.assertNotIn("duplicate_acked_delivery",
                         self._codes(audit))
        self.assertNotIn("cooldown_violation",
                         self._codes(audit))
        self.assertNotIn("retry_bound_exceeded",
                         self._codes(audit))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["policy"]["max_attempts"] = 1
        forged["receipts"][1]["attempt"] = 9
        audit2 = self._audit(self._rehash(forged))
        codes = self._codes(audit2)
        self.assertTrue(
            "receipt_chain_broken" in codes
            or "retry_bound_exceeded" in codes, codes)

    def test_plain_describe_endpoint_get_pure_read(self):
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"], self.AUDIT)
        self.assertEqual(
            parse_ask(
                "verify audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"], self.VERIFY)
        # Neighbours keep their actions.
        self.assertEqual(
            parse_ask("audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.AUDIT, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_findings"])  # noqa: E501
        _base, _watch, report = self._report()
        asked = world_render(
            action="ask",
            text="audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery",  # noqa: E501
            **{self.REPORT_PARAM: report})
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["clean"])
        refused = world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report,
               self.AUDIT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        # GET pure-read parity: audit itself is a read;
        # payloads stay POST-only, delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT}))
        self.assertNotEqual(caught.exception.status, 405)
        for field in (self.REPORT_PARAM, self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.AUDIT,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": "ask",
                        "text": "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"}))  # noqa: E501
        self.assertNotEqual(caught.exception.status, 405)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action":
                    "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"}))  # noqa: E501
        self.assertEqual(caught.exception.status, 405)

class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch(  # noqa: E501
        unittest.TestCase):
    "Delivery audit-watch successor stacked on #669."

    WATCH = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    VERIFY = ("gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify")  # noqa: E501
    PREV = ("previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
    AUDIT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt")  # noqa: E501
    REPORT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report")  # noqa: E501
    RECEIPT_PARAM = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")  # noqa: E501
    PREFIX = ("gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_")  # noqa: E501

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAudit()  # noqa: E501

    def _audit(self, sender_status="acked", **policy_kw):
        base, watch, report = self._base()._report(
            sender_status, **policy_kw)
        audit = self._base()._audit(report)
        return base, watch, report, audit

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_baseline_no_change_and_verify(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertTrue(first["ack_is_not_fixed"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        second = self._watch(
            audit, **{self.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        verified = world_render(
            action=self.VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        third = self._watch(audit, **{self.PREV: audit})
        self.assertEqual(third["event_names"], ["no_change"])

    def test_report_poll_and_rung_down_recovered(self):
        _base, _watch, report, _audit = self._audit()
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        _b, _w, _r, audit = self._audit()
        recovered = self._watch(
            audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])

    def test_new_finding_and_resolved(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        _b, _w, _r, dirty = self._audit(
            sender_status="failed")
        self.assertFalse(dirty["clean"])
        severities = self.PREFIX + "finding_severities"
        second = self._watch(
            dirty, **{self.PREV: first,
                      severities: "critical,high,medium"})
        self.assertIn("new_finding", second["event_names"])
        third = self._watch(
            clean, **{self.PREV: second,
                      severities: "critical,high,medium"})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _base, _watch, _report, clean = self._audit()
        first = self._watch(clean)
        self.assertEqual(first["snapshot"]["ack_rate"], 1.0)
        _b, _w, _r, dead = self._audit(
            sender_status="failed", max_attempts=2)
        self.assertGreater(
            dead["outcome_counts"].get("dead_letter", 0), 0)
        second = self._watch(dead, **{self.PREV: first})
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop", second["event_names"])
        third = self._watch(
            dead, **{self.PREV: second,
                     self.PREFIX + "dead_letter_growth": 100,
                     self.PREFIX + "ack_rate_drop": 1.0})
        self.assertNotIn("dead_letter_growth",
                         third["event_names"])
        self.assertNotIn("ack_rate_drop",
                         third["event_names"])
        fourth = self._watch(
            dead, **{self.PREV: first,
                     self.PREFIX + "ack_rate_floor": 0.5,
                     self.PREFIX + "ack_rate_drop": 1.0,
                     self.PREFIX + "dead_letter_growth": 100})
        self.assertIn("ack_rate_drop", fourth["event_names"])

    def test_fixture_as_live_alarms_every_poll(self):
        base = self._base()
        _b, _w, report = base._report(fixture=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["outcomes"][0]["fixture"] = True
        forged["outcomes"][0]["live"] = True
        audit = base._audit(base._rehash(forged))
        self.assertIn("fixture_as_live",
                      base._codes(audit))
        first = self._watch(audit)
        self.assertIn("fixture_as_live", first["event_names"])
        self.assertFalse(first["valid"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertIn("fixture_as_live",
                      second["event_names"])

    def test_previous_hash_verified_strict(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        refused = self._watch(
            audit, **{self.PREV: tampered})
        self.assertFalse(refused["ok"])
        self.assertIn("hash mismatch", refused["error"])
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["deployed"] = True
        refused = self._watch(audit, **{self.PREV: forged})
        self.assertFalse(refused["ok"])
        bad_current = json.loads(json.dumps(
            audit["audit_receipt"]))
        bad_current["clean"] = False
        rung = self._watch(bad_current)
        self.assertEqual(rung["event_names"], ["rung_down"])

    def test_sealed_spec_thresholds_strict(self):
        _base, _watch, _report, audit = self._audit()
        for kw in (
                {self.PREFIX + "ack_rate_floor": 1.5},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": 0},
                {self.PREFIX + "dead_letter_growth": "2"},
                {self.PREFIX + "finding_severities":
                 "critical,critical"},
                {self.PREFIX + "label":
                 "token=" + "g" * 24}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertNotIn("g" * 24, str(refused))
        labelled = self._watch(
            audit, **{self.PREFIX + "label": "nightly"})
        self.assertEqual(
            labelled["spec"]["label"], "nightly")
        self.assertIn("spec_hash", labelled["spec"])

    def test_verify_refuses_forgery(self):
        _base, _watch, _report, audit = self._audit()
        first = self._watch(audit)
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(
                    delivery="sent_externally"),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r["spec"].update(
                    ack_rate_drop=0.01),
                lambda r: r.update(
                    event_names=["no_change"])):
            forged = json.loads(json.dumps(
                first["watch_receipt"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "watch_hash"}
            forged["watch_hash"] = _hash(core)
            verified = world_render(
                action=self.VERIFY,
                **{self.RECEIPT_PARAM: forged})
            self.assertFalse(verified["valid"], forged)
            self.assertFalse(verified["deployed"])
            self.assertFalse(verified["published"])

    def test_plain_describe_inapplicable(self):
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"  # noqa: E501
                )["action"], self.WATCH)
        self.assertEqual(
            parse_ask(
                "verify watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"], self.VERIFY)  # noqa: E501
        self.assertEqual(
            parse_ask(
                "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "audit gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery"  # noqa: E501
                )["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit")  # noqa: E501
        self.assertEqual(
            parse_ask(
                "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],  # noqa: E501
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")  # noqa: E501
        described = world_render(action="describe")
        for action in (self.WATCH, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_events"])  # noqa: E501
        _base, _watch, _report, audit = self._audit()
        asked = world_render(
            action="ask",
            text="watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit",  # noqa: E501
            **{self.AUDIT_PARAM: audit})
        self.assertTrue(asked["ok"], asked)
        self.assertEqual(asked["event_names"], ["baseline"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit",  # noqa: E501
            **{self.RECEIPT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_get_rung_down_post_parity(self):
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
                "GET", {"action": self.WATCH}))
        self.assertEqual(status, 200)
        rung = json.loads(payload)
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "GET", {
                    "action": "ask",
                    "text": "watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit"}))  # noqa: E501
        self.assertEqual(status, 200)
        self.assertEqual(
            json.loads(payload)["event_names"],
            ["rung_down"])
        _base, _watch, _report, audit = self._audit()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"],
                    self.PREFIX + "label": "nightly",
                    self.PREFIX + "ack_rate_drop": 0.5}))
        self.assertEqual(status, 200)
        first = json.loads(payload)
        self.assertEqual(first["event_names"], ["baseline"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.RECEIPT_PARAM:
                        first["watch_receipt"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for field in (self.PREV, self.RECEIPT_PARAM,
                      self.AUDIT_PARAM):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": self.WATCH,
                            field: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             field)
            self.assertIn("POST-only",
                          caught.exception.message)


class TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery(  # noqa: E501
        unittest.TestCase):
    "Audit-watch delivery successor stacked on #688."

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watch_receipt(self, sender_status="acked", **kw):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _base, _watch, _report, audit = watcher._audit(
            sender_status, **kw)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._policy(**kw)  # noqa: E501

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        watch = self._watch_receipt()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        self.assertIn("policy_spec_hash", report)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertIn("target_hash", envelope)
            self.assertIn("ack is not a fix",
                          json.dumps(envelope["rendered"]))
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_and_tampered_watch_rung_down(self):
        watcher = TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatch()  # noqa: E501
        _b, _w, _r, audit = watcher._audit()
        first = watcher._watch(audit)
        second = watcher._watch(
            audit, **{watcher.PREV: first})
        self.assertEqual(second["event_names"], ["no_change"])
        report = self._deliver(
            second, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_now=1_700_000_000)
        self.assertEqual(report["envelopes_total"], 0)
        self.assertEqual(report["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(report["decisions"]))
        tampered = json.loads(json.dumps(
            first["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive", refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused_sender_untouched(self):
        watch = self._watch_receipt()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        watch = self._watch_receipt()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-1"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "attempted", "acked"] * 2)
        ack = report["receipts"][2]
        self.assertEqual(ack["proof"]["level"], "acked")
        self.assertEqual(seen[0]["target"],
                         "ops-team@example.com")
        self.assertNotIn("ops-team@example.com",
                         json.dumps(report))
        calls = []
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls, [])
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      again["receipts"][-1]["detail"])
        # Forged prior is never exempted into a resend.
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][2]["status"] = "failed"
        calls = []
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked", "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertEqual(calls, [])

    def test_cooldown_suppression_prior(self):
        watch = self._watch_receipt()
        policy = self._policy(cooldown_s=3600)
        calls = {"n": 0}

        def failing(envelope):
            calls["n"] += 1
            return {"status": "failed",
                    "evidence_label": "live"}

        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_000)
        sent = calls["n"]
        self.assertGreater(sent, 0)
        second = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=failing,
            delivery_clock=lambda: 1_700_000_100)
        self.assertEqual(calls["n"], sent)
        self.assertEqual(second["outcome_counts"],
                         {"suppressed": 2})
        self.assertTrue(any(
            "cooldown:" in r["detail"]
            for r in second["receipts"]
            if r["status"] == "suppressed"))

    def test_retry_backoff_dead_letter_and_partial(self):
        watch = self._watch_receipt()
        attempts = {"n": 0}

        def flaky(envelope):
            attempts["n"] += 1
            if envelope["channel"] == "email" and \
                    attempts["n"] == 1:
                return {"status": "nacked",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=3, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=flaky,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertTrue(report["retry_plan"])
        self.assertEqual(report["retry_plan"][0]["backoff_s"],
                         60)
        dead = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2, retry_backoff_s=60),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "failed", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(dead["outcome_counts"],
                         {"dead_letter": 2})
        self.assertEqual(dead["live_acks"], 0)
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            if seen["n"] == 1:
                return {"status": "acked",
                        "evidence_label": "live",
                        "detail": "token=" + "c" * 24}
            return {"status": "failed",
                    "evidence_label": "live"}

        partial = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(partial["partial_delivery"])
        self.assertNotIn("c" * 24, json.dumps(partial))

    def test_fixture_never_live_and_proof_levels(self):
        watch = self._watch_receipt()
        fixture = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"})
        self.assertEqual(fixture["fixture_acks"], 2)
        self.assertEqual(fixture["live_acks"], 0)
        forged = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True, max_attempts=1),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"})
        self.assertEqual(forged["outcome_counts"],
                         {"dead_letter": 2})
        self.assertIn("fixture_as_live_refused",
                      json.dumps(forged["receipts"]))
        for status, level in (("handed_off", "handed_off"),
                              ("received", "received")):
            report = self._deliver(
                watch, gallery_watch_delivery_authorize=True,
                delivery_sender=lambda e, s=status: {
                    "status": s, "evidence_label": "live"})
            self.assertEqual(report["outcome_counts"],
                             {status: 2})
            self.assertTrue(all(
                o["proof_level"] == level
                for o in report["outcomes"]))
            self.assertEqual(report["live_acks"], 0)
            self.assertFalse(report["deployed"])
            self.assertFalse(report["published"])

    def test_verify_refuses_forgery_and_rederives(self):
        watch = self._watch_receipt()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked", "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)

        def verify(rep, **kw):
            return world_render(
                action=self.VERIFY,
                **{self.REPORT_PARAM: rep}, **kw)

        self.assertTrue(verify(report)["valid"])
        for mutate in (
                lambda r: r.update(deployed=True),
                lambda r: r.update(published=True),
                lambda r: r.update(ack_is_not_fixed=False),
                lambda r: r.update(
                    external_send_claimed=True),
                lambda r: r["policy"].update(
                    cooldown_s=999),
                lambda r: r["envelopes"][0].update(
                    target="ops-team@example.com"),
                lambda r: r.update(outcome_counts={})):
            forged = json.loads(json.dumps(
                report["delivery_report"]))
            mutate(forged)
            core = {k: v for k, v in forged.items()
                    if k != "report_hash"}
            forged["report_hash"] = _hash(core)
            self.assertFalse(verify(forged)["valid"], forged)
        other = self._policy()
        other["channels"] = [{
            "channel": "email",
            "target": "other-team@example.com"}]
        bad = verify(
            report,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])

    def test_plain_describe_inapplicable_register(self):
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask(
                "verify gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery")["action"],
            self.VERIFY)
        # Neighbouring plain words keep their actions.
        self.assertEqual(
            parse_ask("watch gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch")
        self.assertEqual(
            parse_ask("deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch")["action"],
            "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery")
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        self.assertIn(
            "fixture_as_live",
            described["caps"][
                "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_event_severity"])
        watch = self._watch_receipt()
        asked = world_render(
            action="ask",
            text="deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch",
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: plan/encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action="gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])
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
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])

    def test_endpoint_post_only_get_405_verify_pure_read(self):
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

        watch = self._watch_receipt()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        # GET delivery 405 any casing + plain words.
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        # Verify is a pure read on GET (report POST-only):
        # not 405, named 400 without the report payload.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestG715DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #715.

    Internal test class name abbreviated like _g715_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _base(self):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()  # noqa: E501

    def _report(self, sender=None, **kw):
        base = self._base()
        watch = base._watch_receipt()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = base._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return base, watch, report

    def _audit(self, report, base=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                base._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_recount_and_verify(self):
        base, watch, report = self._report()
        audit = self._audit(report, base, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=base._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_audit_acked_live_cleanish_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        base, watch, report = self._report(sender=sender)
        audit = self._audit(report, base, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])

    def test_audit_tampered_hash_and_forged_claims(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("report_hash_mismatch", codes)
        self.assertIn("deployed_claim_forged", codes)
        self.assertIn("published_claim_forged", codes)
        self.assertIn("outcome_counts_mismatch", codes)
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])

    def test_audit_fixture_as_live_critical(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        base = self._base()
        watch = base._watch_receipt()
        policy = base._policy(fixture=True)
        report = base._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_refusal_no_echo_and_caps(self):
        _base, _watch, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=supersecretvalue123"
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("supersecretvalue123",
                         json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR715", bad["error"])

    def test_audit_dead_letter_partial_findings(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _base, _watch, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])

    def test_audit_verify_refuses_forgery(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "supersecretvalue123"
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("supersecretvalue123",
                         json.dumps(refused))

    def test_watch_baseline_no_change_and_verify(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        first = self._watch(audit)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_and_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _b, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _b, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        _base, _watch, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _base, _watch, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_plain_word_audit_watch_verify(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])

    def test_endpoint_get_post_parity(self):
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

        base, watch, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        # GET audit/watch/verify pure-read: payload
        # POST-only named 400, never 405.
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        # GET delivery stays 405.
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)

    def test_register_capabilities_mem_read(self):
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #715",
                      captured["description"])


class TestG729AuditWatchDelivery(unittest.TestCase):
    """Delivery+verify successor stacked on #729.

    Internal test class name abbreviated like _g729_*;
    public action/parameter names follow the chain.
    """

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watcher(self):
        return TestG715DeliveryAuditAuditWatch()

    def _watch(self, sender=None):
        watcher = self._watcher()
        _base, _w, report = watcher._report(sender=sender)
        audit = watcher._audit(report)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watcher, watch

    def _policy(self, **kw):
        return TestGalleryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDelivery()._policy(**kw)  # noqa: E501

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def test_encode_only_masked_planned_suppressed_verify(self):
        _watcher, watch = self._watch()
        self.assertEqual(watch["event_names"], ["baseline"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["encode_only"])
        self.assertFalse(report["sender_called"])
        self.assertFalse(report["sender_injected"])
        self.assertEqual(report["delivery"],
                         "encode_only_no_sender")
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            [r["status"] for r in report["receipts"]],
            ["planned", "suppressed"] * 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self.assertIn("op***@example.com", blob)
        for envelope in report["envelopes"]:
            self.assertEqual(envelope["event"], "baseline")
            self.assertFalse(envelope["deployed"])
            self.assertFalse(envelope["published"])
            self.assertTrue(envelope["ack_is_not_fixed"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        self.assertFalse(report["external_send_claimed"])
        self.assertFalse(report["live_delivery_claimed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_no_change_quiet_tampered_watch_rung_down(self):
        watcher, watch = self._watch()
        _b, _w, report = watcher._report()
        audit = watcher._audit(report)
        second = watcher._watch(
            audit, **{watcher.PREV: watch})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        quiet = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(quiet["outcome_counts"], {})
        self.assertIn(
            "quiet_no_change_no_delivery",
            json.dumps(quiet["decisions"]))
        tampered = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self.assertIn("does not re-derive",
                      refused["error"])
        self.assertFalse(refused["deployed"])
        self.assertFalse(refused["published"])

    def test_strict_authorize_truthy_refused(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True",
                          refused["error"])
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertEqual(suppressed["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("unauthorized_encode_only",
                      suppressed["receipts"][1]["detail"])
        self.assertEqual(calls, [])

    def test_injected_sender_ack_dedupe_forged_prior(self):
        _watcher, watch = self._watch()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-729"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["sender_called"])
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(report["fixture_acks"], 0)
        self.assertTrue(report["ack_is_not_fixed"])
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      json.dumps(again["receipts"]))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][0]["status"] = "acked"
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=sender)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])

    def test_cooldown_suppressed_sender_not_called(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        policy = self._policy(cooldown_s=3600)
        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(first["outcome_counts"],
                         {"acked": 2})
        calls.clear()
        # A different baseline watch (acked audit) shares
        # cooldown keys but not envelope hashes.
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        _watcher2, other = self._watch(sender=ack)
        self.assertNotEqual(other["watch_hash"],
                            watch["watch_hash"])
        second = self._deliver(
            other,
            gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_100)
        self.assertTrue(second["ok"], second)
        self.assertIn("cooldown",
                      json.dumps(second["receipts"]))
        self.assertEqual(calls, [])

    def test_retry_dead_letter_partial_named(self):
        _watcher, watch = self._watch()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["partial_delivery"])
        self.assertEqual(
            report["outcome_counts"].get("acked"), 1)
        self.assertEqual(
            report["outcome_counts"].get("dead_letter"), 1)
        self.assertTrue(report["retry_plan"])
        self.assertFalse(report["deployed"])
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)

    def test_fixture_ack_never_live_fixture_as_live(self):
        _watcher, watch = self._watch()

        def fixture_sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=fixture_sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["fixture_acks"], 2)
        self.assertEqual(report["live_acks"], 0)
        for outcome in report["outcomes"]:
            self.assertTrue(outcome["fixture"])
            self.assertFalse(outcome["live"])

        def live_sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=live_sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(refused["receipts"]))
        self.assertEqual(refused["live_acks"], 0)

    def test_verify_forged_claims_hash_mismatch(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["ack_is_not_fixed"] = False
        forged["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: forged})
        self.assertFalse(verified["valid"])
        for finding in ("report_hash_mismatch",
                        "deployed_claim_forged",
                        "published_claim_forged",
                        "ack_fixed_claim_forged",
                        "outcome_counts_mismatch"):
            self.assertIn(finding, verified["findings"])
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])

    def test_verify_rederive_mismatch_secret_no_echo(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        other = self._policy(min_severity="critical")
        bad = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=other)
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])
        secret = json.loads(json.dumps(
            report["delivery_report"]))
        secret["note"] = "token=" + "f" * 24
        refused = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("f" * 24, json.dumps(refused))

    def test_policy_caps_and_sender_result_invalid(self):
        _watcher, watch = self._watch()
        bad_policy = self._policy()
        bad_policy["channels"] = [{
            "channel": "carrier_pigeon",
            "target": "ops@example.com"}]
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=bad_policy,
            gallery_watch_delivery_authorize=True)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "teleported",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("sender_result_invalid",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["live_acks"], 0)
        self.assertFalse(report["external_send_claimed"])

    def test_rung_down_and_new_finding_events_delivered(self):
        watcher = self._watcher()
        rung = watcher._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        report = self._deliver(
            rung, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["envelopes_total"], 2)
        self.assertEqual(
            {e["severity"] for e in report["envelopes"]},
            {"medium"})
        self.assertFalse(report["deployed"])
        self.assertFalse(report["published"])

        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}

        _b, _w, clean_report = watcher._report(sender=ack)
        clean = watcher._audit(clean_report)
        first = watcher._watch(clean)
        _b, _w, dirty_report = watcher._report(sender=fail)
        dirty = watcher._audit(dirty_report)
        second = watcher._watch(
            dirty, **{watcher.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        delivered = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertTrue(delivered["ok"], delivered)
        self.assertIn(
            "new_finding",
            {e["event"] for e in delivered["envelopes"]})
        self.assertTrue(delivered["ack_is_not_fixed"])

    def test_plain_word_describe_neighbours(self):
        phrase = ("deliver gallery delivery audit watch "
                  "delivery audit watch delivery audit "
                  "watch delivery audit watch delivery "
                  "audit watch delivery audit watch "
                  "delivery audit watch delivery audit "
                  "watch delivery audit watch delivery "
                  "audit watch delivery audit watch "
                  "delivery audit watch")
        self.assertEqual(parse_ask(phrase)["action"],
                         self.DELIVER)
        self.assertEqual(
            parse_ask("verify " + phrase.split(" ", 1)[1]
                      + " delivery")["action"],
            self.VERIFY)
        # Neighbouring plain words keep their actions.
        audit_phrase = TestG715DeliveryAuditAuditWatch.AUDIT.rsplit(
            "_audit", 1)[0].replace("_", " ")
        self.assertEqual(
            parse_ask("watch " + audit_phrase + " audit")
            ["action"],
            TestG715DeliveryAuditAuditWatch.WATCH)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        caps = described["caps"]
        key = [k for k in caps if k.endswith(
            "audit_watch_delivery_event_severity")]
        self.assertTrue(key)
        self.assertIn("fixture_as_live", caps[key[-1]])
        _watcher, watch = self._watch()
        asked = world_render(
            action="ask", text=phrase,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True)
        # Plain words never authorize: encode-only.
        self.assertTrue(asked["ok"], asked)
        self.assertTrue(asked["encode_only"])
        self.assertFalse(asked["authorize"])
        self.assertFalse(asked["sender_called"])
        refused = world_render(
            action=self.DELIVER,
            **{self.REPORT_PARAM: {}})
        self.assertFalse(refused["ok"])

    def test_endpoint_post_only_get_405_verify_read(self):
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

        _watcher, watch = self._watch()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now": 1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["encode_only"])
        self.assertFalse(posted["sender_called"])
        self.assertEqual(posted["delivery"],
                         "encode_only_no_sender")
        self.assertFalse(posted["deployed"])
        self.assertFalse(posted["published"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver gallery delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch delivery "
                         "audit watch delivery audit "
                         "watch delivery audit watch "
                         "delivery audit watch"}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)

    def test_register_capabilities_description(self):
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)
                captured["name"] = name

                def deco(fn):
                    captured["func"] = fn
                    return fn
                return deco

        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.assertEqual(
            captured["action_capabilities"][
                self.DELIVER].name, "MEDIA")
        self.assertEqual(
            captured["action_capabilities"][
                self.VERIFY].name, "MEM_READ")
        self.assertIn("stacked on #729",
                      captured["description"])
        self.assertIn(self.REPORT_PARAM,
                      captured["parameters"])
        self.assertIn(self.WATCH_PARAM,
                      captured["parameters"])


class TestG762DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #762.

    Internal test class name abbreviated like _g762_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _deliverer(self):
        return TestG729AuditWatchDelivery()

    def _report(self, sender=None, **kw):
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = deliverer._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return deliverer, watch, report

    def _audit(self, report, deliverer=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                deliverer._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_sent_plan_only_recount_verify(self):
        deliverer, watch, report = self._report()
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)
        self.assertEqual(audit["duplicate_dedupe_keys"], 0)
        self.assertEqual(
            audit["duplicate_cooldown_keys"], 0)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertNotIn(
            "plan_only_sender_hash_present",
            audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=deliverer._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        self.assertFalse(verified["fixed_claimed"])

    def test_audit_acked_live_sent_clean_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        deliverer, watch, report = self._report(
            sender=sender)
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["sent_total"], 2)
        self.assertEqual(audit["plan_only_total"], 0)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_forged_claims_critical(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        for code in ("report_hash_mismatch",
                     "deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "outcome_counts_mismatch"):
            self.assertIn(code, codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged"):
            self.assertEqual(severities[code], "critical")
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_fixture_as_live_critical_every_poll(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        report = deliverer._deliver(
            watch,
            gallery_watch_delivery_policy=deliverer._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_no_echo_caps_wrong_kind(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=" + "x" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("x" * 24, json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR762", bad["error"])

    def test_audit_dead_letter_partial_sent_plan_recount(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _d, _w, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])
        self.assertEqual(
            audit["sent_total"] +
            audit["plan_only_total"] +
            audit["dead_letter_count"] +
            audit["outcome_counts"].get("nacked", 0) +
            audit["outcome_counts"].get("failed", 0),
            audit["outcomes_total"])

    def test_audit_verify_refuses_forgery_secret(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        forged["fixed_claimed"] = True
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        self.assertIn("fixed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["fixed_claimed"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "y" * 24
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("y" * 24, json.dumps(refused))

    def test_watch_baseline_no_change_zero_thresholds_sealed(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        zero = {
            self.PREFIX + "ack_rate_floor": 0,
            self.PREFIX + "ack_rate_drop": 0,
            self.PREFIX + "dead_letter_growth": 0}
        first = self._watch(audit, **zero)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["spec"]["ack_rate_floor"], 0.0)
        self.assertEqual(first["spec"]["ack_rate_drop"], 0.0)
        self.assertEqual(
            first["spec"]["dead_letter_growth"], 0)
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertFalse(first["fixed_claimed"])
        second = self._watch(
            audit, **{self.PREV: first}, **zero)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])
        tampered = json.loads(json.dumps(
            second["watch_receipt"]))
        tampered["spec"]["ack_rate_floor"] = 0.5
        dirty = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: tampered})
        self.assertFalse(dirty["valid"])
        self.assertIn("spec_seal_mismatch",
                      dirty["findings"])
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _d, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _d, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        self.assertFalse(rung["fixed_claimed"])
        _d, _w, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_delivery_keys_rederived_duplicates_plan_only_hash(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["dedupe_key"] = "0" * 64
        forged["envelopes"][1]["cooldown_key"] = \
            forged["envelopes"][0]["cooldown_key"]
        forged["sender_hash"] = "a" * 64
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("delivery_key_mismatch", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(
            severities["delivery_key_mismatch"],
            "critical")
        self.assertIn("duplicate_delivery_key", codes)
        self.assertGreaterEqual(
            audit["duplicate_cooldown_keys"], 1)
        self.assertIn("plan_only_sender_hash_present",
                      codes)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)

    def test_present_or_null_totals_never_zero_filled(self):
        _d, _w, report = self._report()
        stripped = json.loads(json.dumps(
            report["delivery_report"]))
        for key in ("envelopes", "outcomes", "receipts"):
            del stripped[key]
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        for key in ("envelopes_total", "outcomes_total",
                    "receipts_total", "acked",
                    "dead_letter_count", "live_acks",
                    "fixture_acks", "sent_total",
                    "plan_only_total",
                    "duplicate_dedupe_keys",
                    "duplicate_cooldown_keys",
                    "ack_rate"):
            self.assertIsNone(audit[key], key)
        first = self._watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertIsNone(
            first["snapshot"]["dead_letter_count"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertNotIn("dead_letter_growth",
                         second["event_names"])

    def test_plain_describe_endpoint_register_parity(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])
        caps_blob = json.dumps(described["caps"])
        self.assertIn("delivery_key_mismatch", caps_blob)
        self.assertIn("fixture_as_live", caps_blob)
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

        _d, _w, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        self.assertFalse(audit["fixed_claimed"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #762",
                      captured["description"])


class TestG775AuditWatchDelivery(unittest.TestCase):
    """Delivery-of-audit-watch+verify stacked on #775.

    Internal test class name abbreviated like _g775_*;
    public action/parameter names follow the chain.
    """

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watcher(self):
        return TestG762DeliveryAuditAuditWatch()

    def _watch(self, sender=None):
        watcher = self._watcher()
        _d, _w, report = watcher._report(sender=sender)
        audit = watcher._audit(report)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watcher, watch

    def _policy(self, **kw):
        return TestG729AuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def _claims_false(self, out):
        for field in ("deployed", "published",
                      "external_send_claimed",
                      "fixed_claimed"):
            self.assertFalse(out[field], field)
        self.assertTrue(out["ack_is_not_fixed"])

    def test_plan_only_no_sender_named_dirty_verify(self):
        _watcher, watch = self._watch()
        self.assertEqual(watch["event_names"], ["baseline"])
        self.assertFalse(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["plan_only"])
        self.assertTrue(report["encode_only"])
        self.assertTrue(report["summary_only"])
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "plan_only_no_sender")
        self.assertIn("plan_only_no_sender",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["envelopes_total"], 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self._claims_false(verified)

    def test_summary_only_sender_dirty_never_gate(self):
        _watcher, watch = self._watch()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-775"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["plan_only"])
        self.assertEqual(
            report["delivery"],
            "attempted_via_summary_only_injected_sender")
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(len(seen), 2)
        for envelope in seen:
            self.assertTrue(envelope["summary_only"])
            self.assertTrue(envelope["dirty_advisory"])
            for forbidden in ("target", "rendered", "body",
                              "text", "subject", "_target"):
                self.assertNotIn(forbidden, envelope)
            self.assertIn("***", envelope["target_masked"])
            self._claims_false(envelope)
        self._claims_false(report)

    def test_strict_bool_authorize_plan_only_named(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
            self._claims_false(refused)
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertTrue(suppressed["plan_only"])
        self.assertEqual(suppressed["delivery"],
                         "plan_only_unauthorized")
        self.assertIn("plan_only_unauthorized",
                      json.dumps(suppressed["receipts"]))
        self.assertEqual(calls, [])

    def test_tampered_watch_rung_down_sender_untouched(self):
        _watcher, watch = self._watch()
        tampered = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertTrue(refused["plan_only"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self._claims_false(refused)

    def test_no_change_quiet_zero_envelopes(self):
        watcher, watch = self._watch()
        _d, _w, report = watcher._report()
        audit = watcher._audit(report)
        second = watcher._watch(
            audit, **{watcher.PREV: watch})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        quiet = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(quiet["outcome_counts"], {})
        self.assertIn("quiet_no_change_no_delivery",
                      json.dumps(quiet["decisions"]))
        self._claims_false(quiet)

    def test_dedupe_prior_acked_forged_prior_refused(self):
        _watcher, watch = self._watch()
        sender = lambda e: {"status": "acked",  # noqa: E731
                             "evidence_label": "live"}
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      json.dumps(again["receipts"]))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][0]["status"] = "acked"
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=sender)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])

    def test_cooldown_suppressed_sender_not_called(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        policy = self._policy(cooldown_s=3600)
        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(first["outcome_counts"],
                         {"acked": 2})
        calls.clear()
        _w2, other = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        second = self._deliver(
            other, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_100)
        self.assertTrue(second["ok"], second)
        self.assertIn("cooldown",
                      json.dumps(second["receipts"]))
        self.assertEqual(calls, [])

    def test_retry_dead_letter_partial_named(self):
        _watcher, watch = self._watch()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["partial_delivery"])
        self.assertEqual(
            report["outcome_counts"].get("acked"), 1)
        self.assertEqual(
            report["outcome_counts"].get("dead_letter"), 1)
        self.assertTrue(report["retry_plan"])
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)

    def test_fixture_ack_never_live(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["fixture_acks"], 2)
        self.assertEqual(report["live_acks"], 0)
        for outcome in report["outcomes"]:
            self.assertTrue(outcome["fixture"])
            self.assertFalse(outcome["live"])
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(refused["receipts"]))
        self.assertEqual(refused["live_acks"], 0)

    def test_verify_forged_claims(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["ack_is_not_fixed"] = False
        forged["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: forged})
        self.assertFalse(verified["valid"])
        for finding in ("report_hash_mismatch",
                        "deployed_claim_forged",
                        "published_claim_forged",
                        "external_send_claim_forged",
                        "fixed_claim_forged",
                        "summary_only_claim_mismatch",
                        "dirty_advisory_gate_forged",
                        "ack_fixed_claim_forged",
                        "outcome_counts_mismatch"):
            self.assertIn(finding, verified["findings"])
        self._claims_false(verified)

    def test_verify_rederive_secret_no_echo(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        bad = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(
                min_severity="critical"))
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])
        secret = json.loads(json.dumps(
            report["delivery_report"]))
        secret["note"] = "token=" + "f" * 24
        refused = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("f" * 24, json.dumps(refused))

    def test_policy_caps_sender_result_invalid(self):
        _watcher, watch = self._watch()
        bad_policy = self._policy()
        bad_policy["channels"] = [{
            "channel": "carrier_pigeon",
            "target": "ops@example.com"}]
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=bad_policy,
            gallery_watch_delivery_authorize=True)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "teleported",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("sender_result_invalid",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["live_acks"], 0)
        self._claims_false(report)

    def test_clean_watch_not_dirty_ack_not_fixed(self):
        _watcher, watch = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        self.assertTrue(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertFalse(report["dirty_advisory"])
        self.assertEqual(report["live_acks"], 2)
        self.assertTrue(report["ack_is_not_fixed"])
        self._claims_false(report)
        for receipt in report["receipts"]:
            self.assertTrue(receipt["summary_only"])
            self._claims_false(receipt)

    def test_plain_describe_register_endpoint(self):
        phrase = self.DELIVER.replace("_", " ")
        self.assertEqual(
            parse_ask("deliver " + phrase)["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        caps = described["caps"]
        self.assertTrue(any(
            k.endswith("delivery_event_severity")
            for k in caps))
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

        _watcher, watch = self._watch()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now":
                        1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["plan_only"])
        self.assertEqual(posted["delivery"],
                         "plan_only_no_sender")
        self._claims_false(posted)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver " + phrase}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestG792DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #792.

    Internal test class name abbreviated like _g792_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _deliverer(self):
        return TestG775AuditWatchDelivery()

    def _report(self, sender=None, **kw):
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = deliverer._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return deliverer, watch, report

    def _audit(self, report, deliverer=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                deliverer._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_sent_plan_only_recount_verify(self):
        deliverer, watch, report = self._report()
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)
        self.assertEqual(audit["duplicate_dedupe_keys"], 0)
        self.assertEqual(
            audit["duplicate_cooldown_keys"], 0)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertNotIn(
            "plan_only_sender_hash_present",
            audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertTrue(audit["summary_only"])
        self.assertTrue(audit["plan_only"])
        self.assertTrue(audit["dirty_advisory"])
        self.assertFalse(audit["dirty_advisory_is_gate"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=deliverer._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        self.assertFalse(verified["fixed_claimed"])

    def test_audit_acked_live_sent_clean_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        deliverer, watch, report = self._report(
            sender=sender)
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["sent_total"], 2)
        self.assertEqual(audit["plan_only_total"], 0)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_forged_claims_critical(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["plan_only"] = not forged["encode_only"]
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        for code in ("report_hash_mismatch",
                     "deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "summary_only_mismatch",
                     "dirty_advisory_gate_forged",
                     "plan_only_claim_mismatch",
                     "outcome_counts_mismatch"):
            self.assertIn(code, codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "dirty_advisory_gate_forged"):
            self.assertEqual(severities[code], "critical")
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_fixture_as_live_critical_every_poll(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        report = deliverer._deliver(
            watch,
            gallery_watch_delivery_policy=deliverer._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_no_echo_caps_wrong_kind(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=" + "x" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("x" * 24, json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR792", bad["error"])

    def test_audit_dead_letter_partial_sent_plan_recount(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _d, _w, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])
        self.assertEqual(
            audit["sent_total"] +
            audit["plan_only_total"] +
            audit["dead_letter_count"] +
            audit["outcome_counts"].get("nacked", 0) +
            audit["outcome_counts"].get("failed", 0),
            audit["outcomes_total"])

    def test_audit_verify_refuses_forgery_secret(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        forged["fixed_claimed"] = True
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        self.assertIn("fixed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["fixed_claimed"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "y" * 24
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("y" * 24, json.dumps(refused))

    def test_watch_baseline_no_change_zero_thresholds_sealed(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        zero = {
            self.PREFIX + "ack_rate_floor": 0,
            self.PREFIX + "ack_rate_drop": 0,
            self.PREFIX + "dead_letter_growth": 0}
        first = self._watch(audit, **zero)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["spec"]["ack_rate_floor"], 0.0)
        self.assertEqual(first["spec"]["ack_rate_drop"], 0.0)
        self.assertEqual(
            first["spec"]["dead_letter_growth"], 0)
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertFalse(first["fixed_claimed"])
        second = self._watch(
            audit, **{self.PREV: first}, **zero)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])
        tampered = json.loads(json.dumps(
            second["watch_receipt"]))
        tampered["spec"]["ack_rate_floor"] = 0.5
        dirty = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: tampered})
        self.assertFalse(dirty["valid"])
        self.assertIn("spec_seal_mismatch",
                      dirty["findings"])
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _d, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _d, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        self.assertFalse(rung["fixed_claimed"])
        _d, _w, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_delivery_keys_rederived_duplicates_plan_only_hash(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["dedupe_key"] = "0" * 64
        forged["envelopes"][1]["cooldown_key"] = \
            forged["envelopes"][0]["cooldown_key"]
        forged["sender_hash"] = "a" * 64
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("delivery_key_mismatch", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(
            severities["delivery_key_mismatch"],
            "critical")
        self.assertIn("duplicate_delivery_key", codes)
        self.assertGreaterEqual(
            audit["duplicate_cooldown_keys"], 1)
        self.assertIn("plan_only_sender_hash_present",
                      codes)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)

    def test_present_or_null_totals_never_zero_filled(self):
        _d, _w, report = self._report()
        stripped = json.loads(json.dumps(
            report["delivery_report"]))
        for key in ("envelopes", "outcomes", "receipts"):
            del stripped[key]
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        for key in ("envelopes_total", "outcomes_total",
                    "receipts_total", "acked",
                    "dead_letter_count", "live_acks",
                    "fixture_acks", "sent_total",
                    "plan_only_total",
                    "duplicate_dedupe_keys",
                    "duplicate_cooldown_keys",
                    "ack_rate"):
            self.assertIsNone(audit[key], key)
        first = self._watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertIsNone(
            first["snapshot"]["dead_letter_count"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertNotIn("dead_letter_growth",
                         second["event_names"])

    def test_plain_describe_endpoint_register_parity(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])
        caps_blob = json.dumps(described["caps"])
        self.assertIn("delivery_key_mismatch", caps_blob)
        self.assertIn("fixture_as_live", caps_blob)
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

        _d, _w, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        self.assertFalse(audit["fixed_claimed"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #792",
                      captured["description"])


class TestG818AuditWatchDelivery(unittest.TestCase):
    """Delivery-of-audit-watch+verify stacked on #818.

    Internal test class name abbreviated like _g818_*;
    public action/parameter names follow the chain.
    """

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watcher(self):
        return TestG792DeliveryAuditAuditWatch()

    def _watch(self, sender=None):
        watcher = self._watcher()
        _d, _w, report = watcher._report(sender=sender)
        audit = watcher._audit(report)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watcher, watch

    def _policy(self, **kw):
        return TestG775AuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def _claims_false(self, out):
        for field in ("deployed", "published",
                      "external_send_claimed",
                      "fixed_claimed"):
            self.assertFalse(out[field], field)
        self.assertTrue(out["ack_is_not_fixed"])

    def test_plan_only_no_sender_named_dirty_verify(self):
        _watcher, watch = self._watch()
        self.assertEqual(watch["event_names"], ["baseline"])
        self.assertFalse(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["plan_only"])
        self.assertTrue(report["encode_only"])
        self.assertTrue(report["summary_only"])
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "plan_only_no_sender")
        self.assertIn("plan_only_no_sender",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["envelopes_total"], 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self._claims_false(verified)

    def test_summary_only_sender_dirty_never_gate(self):
        _watcher, watch = self._watch()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-818"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["plan_only"])
        self.assertEqual(
            report["delivery"],
            "attempted_via_summary_only_injected_sender")
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(len(seen), 2)
        for envelope in seen:
            self.assertTrue(envelope["summary_only"])
            self.assertTrue(envelope["dirty_advisory"])
            for forbidden in ("target", "rendered", "body",
                              "text", "subject", "_target"):
                self.assertNotIn(forbidden, envelope)
            self.assertIn("***", envelope["target_masked"])
            self._claims_false(envelope)
        self._claims_false(report)

    def test_strict_bool_authorize_plan_only_named(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
            self._claims_false(refused)
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertTrue(suppressed["plan_only"])
        self.assertEqual(suppressed["delivery"],
                         "plan_only_unauthorized")
        self.assertIn("plan_only_unauthorized",
                      json.dumps(suppressed["receipts"]))
        self.assertEqual(calls, [])

    def test_tampered_watch_rung_down_sender_untouched(self):
        _watcher, watch = self._watch()
        tampered = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertTrue(refused["plan_only"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self._claims_false(refused)

    def test_no_change_quiet_zero_envelopes(self):
        watcher, watch = self._watch()
        _d, _w, report = watcher._report()
        audit = watcher._audit(report)
        second = watcher._watch(
            audit, **{watcher.PREV: watch})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        quiet = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(quiet["outcome_counts"], {})
        self.assertIn("quiet_no_change_no_delivery",
                      json.dumps(quiet["decisions"]))
        self._claims_false(quiet)

    def test_dedupe_prior_acked_forged_prior_refused(self):
        _watcher, watch = self._watch()
        sender = lambda e: {"status": "acked",  # noqa: E731
                             "evidence_label": "live"}
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      json.dumps(again["receipts"]))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][0]["status"] = "acked"
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=sender)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])

    def test_cooldown_suppressed_sender_not_called(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        policy = self._policy(cooldown_s=3600)
        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(first["outcome_counts"],
                         {"acked": 2})
        calls.clear()
        _w2, other = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        second = self._deliver(
            other, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_100)
        self.assertTrue(second["ok"], second)
        self.assertIn("cooldown",
                      json.dumps(second["receipts"]))
        self.assertEqual(calls, [])

    def test_retry_dead_letter_partial_named(self):
        _watcher, watch = self._watch()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["partial_delivery"])
        self.assertEqual(
            report["outcome_counts"].get("acked"), 1)
        self.assertEqual(
            report["outcome_counts"].get("dead_letter"), 1)
        self.assertTrue(report["retry_plan"])
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)

    def test_fixture_ack_never_live(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["fixture_acks"], 2)
        self.assertEqual(report["live_acks"], 0)
        for outcome in report["outcomes"]:
            self.assertTrue(outcome["fixture"])
            self.assertFalse(outcome["live"])
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(refused["receipts"]))
        self.assertEqual(refused["live_acks"], 0)

    def test_verify_forged_claims(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["ack_is_not_fixed"] = False
        forged["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: forged})
        self.assertFalse(verified["valid"])
        for finding in ("report_hash_mismatch",
                        "deployed_claim_forged",
                        "published_claim_forged",
                        "external_send_claim_forged",
                        "fixed_claim_forged",
                        "summary_only_claim_mismatch",
                        "dirty_advisory_gate_forged",
                        "ack_fixed_claim_forged",
                        "outcome_counts_mismatch"):
            self.assertIn(finding, verified["findings"])
        self._claims_false(verified)

    def test_verify_rederive_secret_no_echo(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        bad = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(
                min_severity="critical"))
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])
        secret = json.loads(json.dumps(
            report["delivery_report"]))
        secret["note"] = "token=" + "f" * 24
        refused = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("f" * 24, json.dumps(refused))

    def test_policy_caps_sender_result_invalid(self):
        _watcher, watch = self._watch()
        bad_policy = self._policy()
        bad_policy["channels"] = [{
            "channel": "carrier_pigeon",
            "target": "ops@example.com"}]
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=bad_policy,
            gallery_watch_delivery_authorize=True)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "teleported",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("sender_result_invalid",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["live_acks"], 0)
        self._claims_false(report)

    def test_clean_watch_not_dirty_ack_not_fixed(self):
        _watcher, watch = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        self.assertTrue(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertFalse(report["dirty_advisory"])
        self.assertEqual(report["live_acks"], 2)
        self.assertTrue(report["ack_is_not_fixed"])
        self._claims_false(report)
        for receipt in report["receipts"]:
            self.assertTrue(receipt["summary_only"])
            self._claims_false(receipt)

    def test_plain_describe_register_endpoint(self):
        phrase = self.DELIVER.replace("_", " ")
        self.assertEqual(
            parse_ask("deliver " + phrase)["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        caps = described["caps"]
        self.assertTrue(any(
            k.endswith("delivery_event_severity")
            for k in caps))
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

        _watcher, watch = self._watch()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now":
                        1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["plan_only"])
        self.assertEqual(posted["delivery"],
                         "plan_only_no_sender")
        self._claims_false(posted)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver " + phrase}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)

class TestG840DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #840.

    Internal test class name abbreviated like _g840_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _deliverer(self):
        return TestG818AuditWatchDelivery()

    def _report(self, sender=None, **kw):
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = deliverer._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return deliverer, watch, report

    def _audit(self, report, deliverer=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                deliverer._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_sent_plan_only_recount_verify(self):
        deliverer, watch, report = self._report()
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)
        self.assertEqual(audit["duplicate_dedupe_keys"], 0)
        self.assertEqual(
            audit["duplicate_cooldown_keys"], 0)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertNotIn(
            "plan_only_sender_hash_present",
            audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertTrue(audit["summary_only"])
        self.assertTrue(audit["plan_only"])
        self.assertTrue(audit["dirty_advisory"])
        self.assertFalse(audit["dirty_advisory_is_gate"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=deliverer._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        self.assertFalse(verified["fixed_claimed"])

    def test_audit_acked_live_sent_clean_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        deliverer, watch, report = self._report(
            sender=sender)
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["sent_total"], 2)
        self.assertEqual(audit["plan_only_total"], 0)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_forged_claims_critical(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["plan_only"] = not forged["encode_only"]
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        for code in ("report_hash_mismatch",
                     "deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "summary_only_mismatch",
                     "dirty_advisory_gate_forged",
                     "plan_only_claim_mismatch",
                     "outcome_counts_mismatch"):
            self.assertIn(code, codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "dirty_advisory_gate_forged"):
            self.assertEqual(severities[code], "critical")
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_fixture_as_live_critical_every_poll(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        report = deliverer._deliver(
            watch,
            gallery_watch_delivery_policy=deliverer._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_no_echo_caps_wrong_kind(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=" + "x" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("x" * 24, json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR840", bad["error"])

    def test_audit_dead_letter_partial_sent_plan_recount(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _d, _w, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])
        self.assertEqual(
            audit["sent_total"] +
            audit["plan_only_total"] +
            audit["dead_letter_count"] +
            audit["outcome_counts"].get("nacked", 0) +
            audit["outcome_counts"].get("failed", 0),
            audit["outcomes_total"])

    def test_audit_verify_refuses_forgery_secret(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        forged["fixed_claimed"] = True
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        self.assertIn("fixed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["fixed_claimed"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "y" * 24
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("y" * 24, json.dumps(refused))

    def test_watch_baseline_no_change_zero_thresholds_sealed(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        zero = {
            self.PREFIX + "ack_rate_floor": 0,
            self.PREFIX + "ack_rate_drop": 0,
            self.PREFIX + "dead_letter_growth": 0}
        first = self._watch(audit, **zero)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["spec"]["ack_rate_floor"], 0.0)
        self.assertEqual(first["spec"]["ack_rate_drop"], 0.0)
        self.assertEqual(
            first["spec"]["dead_letter_growth"], 0)
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertFalse(first["fixed_claimed"])
        second = self._watch(
            audit, **{self.PREV: first}, **zero)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])
        tampered = json.loads(json.dumps(
            second["watch_receipt"]))
        tampered["spec"]["ack_rate_floor"] = 0.5
        dirty = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: tampered})
        self.assertFalse(dirty["valid"])
        self.assertIn("spec_seal_mismatch",
                      dirty["findings"])
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _d, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _d, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        self.assertFalse(rung["fixed_claimed"])
        _d, _w, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_delivery_keys_rederived_duplicates_plan_only_hash(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["dedupe_key"] = "0" * 64
        forged["envelopes"][1]["cooldown_key"] = \
            forged["envelopes"][0]["cooldown_key"]
        forged["sender_hash"] = "a" * 64
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("delivery_key_mismatch", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(
            severities["delivery_key_mismatch"],
            "critical")
        self.assertIn("duplicate_delivery_key", codes)
        self.assertGreaterEqual(
            audit["duplicate_cooldown_keys"], 1)
        self.assertIn("plan_only_sender_hash_present",
                      codes)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)

    def test_present_or_null_totals_never_zero_filled(self):
        _d, _w, report = self._report()
        stripped = json.loads(json.dumps(
            report["delivery_report"]))
        for key in ("envelopes", "outcomes", "receipts"):
            del stripped[key]
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        for key in ("envelopes_total", "outcomes_total",
                    "receipts_total", "acked",
                    "dead_letter_count", "live_acks",
                    "fixture_acks", "sent_total",
                    "plan_only_total",
                    "duplicate_dedupe_keys",
                    "duplicate_cooldown_keys",
                    "ack_rate"):
            self.assertIsNone(audit[key], key)
        first = self._watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertIsNone(
            first["snapshot"]["dead_letter_count"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertNotIn("dead_letter_growth",
                         second["event_names"])

    def test_plain_describe_endpoint_register_parity(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])
        caps_blob = json.dumps(described["caps"])
        self.assertIn("delivery_key_mismatch", caps_blob)
        self.assertIn("fixture_as_live", caps_blob)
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

        _d, _w, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        self.assertFalse(audit["fixed_claimed"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #840",
                      captured["description"])


class TestG851AuditWatchDelivery(unittest.TestCase):
    """Delivery-of-audit-watch+verify stacked on #851.

    Internal test class name abbreviated like _g851_*;
    public action/parameter names follow the chain.
    """

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watcher(self):
        return TestG840DeliveryAuditAuditWatch()

    def _watch(self, sender=None):
        watcher = self._watcher()
        _d, _w, report = watcher._report(sender=sender)
        audit = watcher._audit(report)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watcher, watch

    def _policy(self, **kw):
        return TestG775AuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def _claims_false(self, out):
        for field in ("deployed", "published",
                      "external_send_claimed",
                      "fixed_claimed"):
            self.assertFalse(out[field], field)
        self.assertTrue(out["ack_is_not_fixed"])

    def test_plan_only_no_sender_named_dirty_verify(self):
        _watcher, watch = self._watch()
        self.assertEqual(watch["event_names"], ["baseline"])
        self.assertFalse(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["plan_only"])
        self.assertTrue(report["encode_only"])
        self.assertTrue(report["summary_only"])
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "plan_only_no_sender")
        self.assertIn("plan_only_no_sender",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["envelopes_total"], 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self._claims_false(verified)

    def test_summary_only_sender_dirty_never_gate(self):
        _watcher, watch = self._watch()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-851"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["plan_only"])
        self.assertEqual(
            report["delivery"],
            "attempted_via_summary_only_injected_sender")
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(len(seen), 2)
        for envelope in seen:
            self.assertTrue(envelope["summary_only"])
            self.assertTrue(envelope["dirty_advisory"])
            for forbidden in ("target", "rendered", "body",
                              "text", "subject", "_target"):
                self.assertNotIn(forbidden, envelope)
            self.assertIn("***", envelope["target_masked"])
            self._claims_false(envelope)
        self._claims_false(report)

    def test_strict_bool_authorize_plan_only_named(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
            self._claims_false(refused)
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertTrue(suppressed["plan_only"])
        self.assertEqual(suppressed["delivery"],
                         "plan_only_unauthorized")
        self.assertIn("plan_only_unauthorized",
                      json.dumps(suppressed["receipts"]))
        self.assertEqual(calls, [])

    def test_tampered_watch_rung_down_sender_untouched(self):
        _watcher, watch = self._watch()
        tampered = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertTrue(refused["plan_only"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self._claims_false(refused)

    def test_no_change_quiet_zero_envelopes(self):
        watcher, watch = self._watch()
        _d, _w, report = watcher._report()
        audit = watcher._audit(report)
        second = watcher._watch(
            audit, **{watcher.PREV: watch})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        quiet = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(quiet["outcome_counts"], {})
        self.assertIn("quiet_no_change_no_delivery",
                      json.dumps(quiet["decisions"]))
        self._claims_false(quiet)

    def test_dedupe_prior_acked_forged_prior_refused(self):
        _watcher, watch = self._watch()
        sender = lambda e: {"status": "acked",  # noqa: E731
                             "evidence_label": "live"}
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      json.dumps(again["receipts"]))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][0]["status"] = "acked"
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=sender)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])

    def test_cooldown_suppressed_sender_not_called(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        policy = self._policy(cooldown_s=3600)
        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(first["outcome_counts"],
                         {"acked": 2})
        calls.clear()
        _w2, other = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        second = self._deliver(
            other, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_100)
        self.assertTrue(second["ok"], second)
        self.assertIn("cooldown",
                      json.dumps(second["receipts"]))
        self.assertEqual(calls, [])

    def test_retry_dead_letter_partial_named(self):
        _watcher, watch = self._watch()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["partial_delivery"])
        self.assertEqual(
            report["outcome_counts"].get("acked"), 1)
        self.assertEqual(
            report["outcome_counts"].get("dead_letter"), 1)
        self.assertTrue(report["retry_plan"])
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)

    def test_fixture_ack_never_live(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["fixture_acks"], 2)
        self.assertEqual(report["live_acks"], 0)
        for outcome in report["outcomes"]:
            self.assertTrue(outcome["fixture"])
            self.assertFalse(outcome["live"])
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(refused["receipts"]))
        self.assertEqual(refused["live_acks"], 0)

    def test_verify_forged_claims(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["ack_is_not_fixed"] = False
        forged["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: forged})
        self.assertFalse(verified["valid"])
        for finding in ("report_hash_mismatch",
                        "deployed_claim_forged",
                        "published_claim_forged",
                        "external_send_claim_forged",
                        "fixed_claim_forged",
                        "summary_only_claim_mismatch",
                        "dirty_advisory_gate_forged",
                        "ack_fixed_claim_forged",
                        "outcome_counts_mismatch"):
            self.assertIn(finding, verified["findings"])
        self._claims_false(verified)

    def test_verify_rederive_secret_no_echo(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        bad = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(
                min_severity="critical"))
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])
        secret = json.loads(json.dumps(
            report["delivery_report"]))
        secret["note"] = "token=" + "f" * 24
        refused = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("f" * 24, json.dumps(refused))

    def test_policy_caps_sender_result_invalid(self):
        _watcher, watch = self._watch()
        bad_policy = self._policy()
        bad_policy["channels"] = [{
            "channel": "carrier_pigeon",
            "target": "ops@example.com"}]
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=bad_policy,
            gallery_watch_delivery_authorize=True)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "teleported",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("sender_result_invalid",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["live_acks"], 0)
        self._claims_false(report)

    def test_clean_watch_not_dirty_ack_not_fixed(self):
        _watcher, watch = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        self.assertTrue(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertFalse(report["dirty_advisory"])
        self.assertEqual(report["live_acks"], 2)
        self.assertTrue(report["ack_is_not_fixed"])
        self._claims_false(report)
        for receipt in report["receipts"]:
            self.assertTrue(receipt["summary_only"])
            self._claims_false(receipt)

    def test_plain_describe_register_endpoint(self):
        phrase = self.DELIVER.replace("_", " ")
        self.assertEqual(
            parse_ask("deliver " + phrase)["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        caps = described["caps"]
        self.assertTrue(any(
            k.endswith("delivery_event_severity")
            for k in caps))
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

        _watcher, watch = self._watch()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now":
                        1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["plan_only"])
        self.assertEqual(posted["delivery"],
                         "plan_only_no_sender")
        self._claims_false(posted)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver " + phrase}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestG866DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #866.

    Internal test class name abbreviated like _g866_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _deliverer(self):
        return TestG851AuditWatchDelivery()

    def _report(self, sender=None, **kw):
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = deliverer._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return deliverer, watch, report

    def _audit(self, report, deliverer=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                deliverer._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_sent_plan_only_recount_verify(self):
        deliverer, watch, report = self._report()
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)
        self.assertEqual(audit["duplicate_dedupe_keys"], 0)
        self.assertEqual(
            audit["duplicate_cooldown_keys"], 0)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertNotIn(
            "plan_only_sender_hash_present",
            audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertTrue(audit["summary_only"])
        self.assertTrue(audit["plan_only"])
        self.assertTrue(audit["dirty_advisory"])
        self.assertFalse(audit["dirty_advisory_is_gate"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=deliverer._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        self.assertFalse(verified["fixed_claimed"])

    def test_audit_acked_live_sent_clean_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        deliverer, watch, report = self._report(
            sender=sender)
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["sent_total"], 2)
        self.assertEqual(audit["plan_only_total"], 0)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_forged_claims_critical(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["plan_only"] = not forged["encode_only"]
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        for code in ("report_hash_mismatch",
                     "deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "summary_only_mismatch",
                     "dirty_advisory_gate_forged",
                     "plan_only_claim_mismatch",
                     "outcome_counts_mismatch"):
            self.assertIn(code, codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "dirty_advisory_gate_forged"):
            self.assertEqual(severities[code], "critical")
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_fixture_as_live_critical_every_poll(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        report = deliverer._deliver(
            watch,
            gallery_watch_delivery_policy=deliverer._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_no_echo_caps_wrong_kind(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=" + "x" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("x" * 24, json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR866", bad["error"])

    def test_audit_dead_letter_partial_sent_plan_recount(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _d, _w, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])
        self.assertEqual(
            audit["sent_total"] +
            audit["plan_only_total"] +
            audit["dead_letter_count"] +
            audit["outcome_counts"].get("nacked", 0) +
            audit["outcome_counts"].get("failed", 0),
            audit["outcomes_total"])

    def test_audit_verify_refuses_forgery_secret(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        forged["fixed_claimed"] = True
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        self.assertIn("fixed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["fixed_claimed"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "y" * 24
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("y" * 24, json.dumps(refused))

    def test_watch_baseline_no_change_zero_thresholds_sealed(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        zero = {
            self.PREFIX + "ack_rate_floor": 0,
            self.PREFIX + "ack_rate_drop": 0,
            self.PREFIX + "dead_letter_growth": 0}
        first = self._watch(audit, **zero)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["spec"]["ack_rate_floor"], 0.0)
        self.assertEqual(first["spec"]["ack_rate_drop"], 0.0)
        self.assertEqual(
            first["spec"]["dead_letter_growth"], 0)
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertFalse(first["fixed_claimed"])
        second = self._watch(
            audit, **{self.PREV: first}, **zero)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])
        tampered = json.loads(json.dumps(
            second["watch_receipt"]))
        tampered["spec"]["ack_rate_floor"] = 0.5
        dirty = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: tampered})
        self.assertFalse(dirty["valid"])
        self.assertIn("spec_seal_mismatch",
                      dirty["findings"])
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _d, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _d, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        self.assertFalse(rung["fixed_claimed"])
        _d, _w, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_delivery_keys_rederived_duplicates_plan_only_hash(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["dedupe_key"] = "0" * 64
        forged["envelopes"][1]["cooldown_key"] = \
            forged["envelopes"][0]["cooldown_key"]
        forged["sender_hash"] = "a" * 64
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("delivery_key_mismatch", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(
            severities["delivery_key_mismatch"],
            "critical")
        self.assertIn("duplicate_delivery_key", codes)
        self.assertGreaterEqual(
            audit["duplicate_cooldown_keys"], 1)
        self.assertIn("plan_only_sender_hash_present",
                      codes)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)

    def test_present_or_null_totals_never_zero_filled(self):
        _d, _w, report = self._report()
        stripped = json.loads(json.dumps(
            report["delivery_report"]))
        for key in ("envelopes", "outcomes", "receipts"):
            del stripped[key]
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        for key in ("envelopes_total", "outcomes_total",
                    "receipts_total", "acked",
                    "dead_letter_count", "live_acks",
                    "fixture_acks", "sent_total",
                    "plan_only_total",
                    "duplicate_dedupe_keys",
                    "duplicate_cooldown_keys",
                    "ack_rate"):
            self.assertIsNone(audit[key], key)
        first = self._watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertIsNone(
            first["snapshot"]["dead_letter_count"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertNotIn("dead_letter_growth",
                         second["event_names"])

    def test_plain_describe_endpoint_register_parity(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])
        caps_blob = json.dumps(described["caps"])
        self.assertIn("delivery_key_mismatch", caps_blob)
        self.assertIn("fixture_as_live", caps_blob)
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

        _d, _w, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        self.assertFalse(audit["fixed_claimed"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #866",
                      captured["description"])


class TestG876AuditWatchDelivery(unittest.TestCase):
    """Delivery-of-audit-watch+verify stacked on #876.

    Internal test class name abbreviated like _g876_*;
    public action/parameter names follow the chain.
    """

    DELIVER = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery"
    VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_verify"
    WATCH_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"

    def _watcher(self):
        return TestG866DeliveryAuditAuditWatch()

    def _watch(self, sender=None):
        watcher = self._watcher()
        _d, _w, report = watcher._report(sender=sender)
        audit = watcher._audit(report)
        watch = watcher._watch(audit)
        self.assertTrue(watch["ok"], watch)
        return watcher, watch

    def _policy(self, **kw):
        return TestG775AuditWatchDelivery()._policy(**kw)

    def _deliver(self, watch, **kw):
        kw.setdefault("gallery_watch_delivery_policy",
                      self._policy())
        kw.setdefault("gallery_watch_delivery_now",
                      1_700_000_000)
        return world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: watch["watch_receipt"]},
            **kw)

    def _claims_false(self, out):
        for field in ("deployed", "published",
                      "external_send_claimed",
                      "fixed_claimed"):
            self.assertFalse(out[field], field)
        self.assertTrue(out["ack_is_not_fixed"])

    def test_plan_only_no_sender_named_dirty_verify(self):
        _watcher, watch = self._watch()
        self.assertEqual(watch["event_names"], ["baseline"])
        self.assertFalse(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["plan_only"])
        self.assertTrue(report["encode_only"])
        self.assertTrue(report["summary_only"])
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["sender_called"])
        self.assertEqual(report["delivery"],
                         "plan_only_no_sender")
        self.assertIn("plan_only_no_sender",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["envelopes_total"], 2)
        blob = json.dumps(report)
        self.assertNotIn("ops-team@example.com", blob)
        self.assertNotIn("#gallery-alerts", blob)
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy())
        self.assertTrue(verified["valid"], verified)
        self._claims_false(verified)

    def test_summary_only_sender_dirty_never_gate(self):
        _watcher, watch = self._watch()
        seen = []

        def sender(envelope):
            seen.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-876"}

        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["dirty_advisory"])
        self.assertFalse(report["dirty_advisory_is_gate"])
        self.assertFalse(report["plan_only"])
        self.assertEqual(
            report["delivery"],
            "attempted_via_summary_only_injected_sender")
        self.assertEqual(report["outcome_counts"],
                         {"acked": 2})
        self.assertEqual(report["live_acks"], 2)
        self.assertEqual(len(seen), 2)
        for envelope in seen:
            self.assertTrue(envelope["summary_only"])
            self.assertTrue(envelope["dirty_advisory"])
            for forbidden in ("target", "rendered", "body",
                              "text", "subject", "_target"):
                self.assertNotIn(forbidden, envelope)
            self.assertIn("***", envelope["target_masked"])
            self._claims_false(envelope)
        self._claims_false(report)

    def test_strict_bool_authorize_plan_only_named(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        for bad in (1, "true", "yes", [True]):
            refused = self._deliver(
                watch,
                gallery_watch_delivery_authorize=bad,
                delivery_sender=sender)
            self.assertFalse(refused["ok"], bad)
            self.assertIn("exactly True", refused["error"])
            self._claims_false(refused)
        suppressed = self._deliver(
            watch, gallery_watch_delivery_authorize=False,
            delivery_sender=sender)
        self.assertTrue(suppressed["ok"], suppressed)
        self.assertTrue(suppressed["plan_only"])
        self.assertEqual(suppressed["delivery"],
                         "plan_only_unauthorized")
        self.assertIn("plan_only_unauthorized",
                      json.dumps(suppressed["receipts"]))
        self.assertEqual(calls, [])

    def test_tampered_watch_rung_down_sender_untouched(self):
        _watcher, watch = self._watch()
        tampered = json.loads(json.dumps(
            watch["watch_receipt"]))
        tampered["snapshot"]["acked"] = 99
        calls = []
        refused = world_render(
            action=self.DELIVER,
            **{self.WATCH_PARAM: tampered},
            gallery_watch_delivery_policy=self._policy(),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: calls.append(e) or {
                "status": "acked",
                "evidence_label": "live"})
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertTrue(refused["plan_only"])
        self.assertFalse(refused["sender_called"])
        self.assertEqual(calls, [])
        self._claims_false(refused)

    def test_no_change_quiet_zero_envelopes(self):
        watcher, watch = self._watch()
        _d, _w, report = watcher._report()
        audit = watcher._audit(report)
        second = watcher._watch(
            audit, **{watcher.PREV: watch})
        self.assertEqual(second["event_names"],
                         ["no_change"])
        quiet = self._deliver(
            second, gallery_watch_delivery_authorize=True)
        self.assertTrue(quiet["ok"], quiet)
        self.assertEqual(quiet["envelopes_total"], 0)
        self.assertEqual(quiet["outcome_counts"], {})
        self.assertIn("quiet_no_change_no_delivery",
                      json.dumps(quiet["decisions"]))
        self._claims_false(quiet)

    def test_dedupe_prior_acked_forged_prior_refused(self):
        _watcher, watch = self._watch()
        sender = lambda e: {"status": "acked",  # noqa: E731
                             "evidence_label": "live"}
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        again = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=report,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(again["outcome_counts"],
                         {"suppressed": 2})
        self.assertIn("duplicate_already_acked",
                      json.dumps(again["receipts"]))
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["receipts"][0]["status"] = "acked"
        refused = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=forged,
            delivery_sender=sender)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])

    def test_cooldown_suppressed_sender_not_called(self):
        _watcher, watch = self._watch()
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked",
                    "evidence_label": "live"}

        policy = self._policy(cooldown_s=3600)
        first = self._deliver(
            watch, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(first["outcome_counts"],
                         {"acked": 2})
        calls.clear()
        _w2, other = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        second = self._deliver(
            other, gallery_watch_delivery_policy=policy,
            gallery_watch_delivery_authorize=True,
            gallery_watch_delivery_prior=first,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_100)
        self.assertTrue(second["ok"], second)
        self.assertIn("cooldown",
                      json.dumps(second["receipts"]))
        self.assertEqual(calls, [])

    def test_retry_dead_letter_partial_named(self):
        _watcher, watch = self._watch()
        seen = {"n": 0}

        def mixed(envelope):
            seen["n"] += 1
            return {"status": "acked" if seen["n"] == 1
                    else "failed",
                    "evidence_label": "live"}

        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                max_attempts=2),
            gallery_watch_delivery_authorize=True,
            delivery_sender=mixed,
            delivery_clock=lambda: 1_700_000_000)
        self.assertTrue(report["partial_delivery"])
        self.assertEqual(
            report["outcome_counts"].get("acked"), 1)
        self.assertEqual(
            report["outcome_counts"].get("dead_letter"), 1)
        self.assertTrue(report["retry_plan"])
        self._claims_false(report)
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report})
        self.assertTrue(verified["valid"], verified)

    def test_fixture_ack_never_live(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "fixture"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertEqual(report["fixture_acks"], 2)
        self.assertEqual(report["live_acks"], 0)
        for outcome in report["outcomes"]:
            self.assertTrue(outcome["fixture"])
            self.assertFalse(outcome["live"])
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=self._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("fixture_as_live_refused",
                      json.dumps(refused["receipts"]))
        self.assertEqual(refused["live_acks"], 0)

    def test_verify_forged_claims(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["ack_is_not_fixed"] = False
        forged["outcome_counts"] = {"acked": 99}
        verified = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: forged})
        self.assertFalse(verified["valid"])
        for finding in ("report_hash_mismatch",
                        "deployed_claim_forged",
                        "published_claim_forged",
                        "external_send_claim_forged",
                        "fixed_claim_forged",
                        "summary_only_claim_mismatch",
                        "dirty_advisory_gate_forged",
                        "ack_fixed_claim_forged",
                        "outcome_counts_mismatch"):
            self.assertIn(finding, verified["findings"])
        self._claims_false(verified)

    def test_verify_rederive_secret_no_echo(self):
        _watcher, watch = self._watch()
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True)
        bad = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: report,
               self.WATCH_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=self._policy(
                min_severity="critical"))
        self.assertFalse(bad["valid"])
        self.assertIn("envelopes_do_not_rederive",
                      bad["findings"])
        secret = json.loads(json.dumps(
            report["delivery_report"]))
        secret["note"] = "token=" + "f" * 24
        refused = world_render(
            action=self.VERIFY,
            **{self.REPORT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("f" * 24, json.dumps(refused))

    def test_policy_caps_sender_result_invalid(self):
        _watcher, watch = self._watch()
        bad_policy = self._policy()
        bad_policy["channels"] = [{
            "channel": "carrier_pigeon",
            "target": "ops@example.com"}]
        refused = self._deliver(
            watch,
            gallery_watch_delivery_policy=bad_policy,
            gallery_watch_delivery_authorize=True)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["rung_down"])
        self.assertFalse(refused["sender_called"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "teleported",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertIn("sender_result_invalid",
                      json.dumps(report["receipts"]))
        self.assertEqual(report["live_acks"], 0)
        self._claims_false(report)

    def test_clean_watch_not_dirty_ack_not_fixed(self):
        _watcher, watch = self._watch(sender=lambda e: {
            "status": "acked", "evidence_label": "live"})
        self.assertTrue(watch["snapshot"]["clean"])
        report = self._deliver(
            watch, gallery_watch_delivery_authorize=True,
            delivery_sender=lambda e: {
                "status": "acked",
                "evidence_label": "live"},
            delivery_clock=lambda: 1_700_000_000)
        self.assertFalse(report["dirty_advisory"])
        self.assertEqual(report["live_acks"], 2)
        self.assertTrue(report["ack_is_not_fixed"])
        self._claims_false(report)
        for receipt in report["receipts"]:
            self.assertTrue(receipt["summary_only"])
            self._claims_false(receipt)

    def test_plain_describe_register_endpoint(self):
        phrase = self.DELIVER.replace("_", " ")
        self.assertEqual(
            parse_ask("deliver " + phrase)["action"],
            self.DELIVER)
        self.assertEqual(
            parse_ask("verify " + phrase)["action"],
            self.VERIFY)
        described = world_render(action="describe")
        for action in (self.DELIVER, self.VERIFY):
            self.assertIn(action, described["actions"])
        caps = described["caps"]
        self.assertTrue(any(
            k.endswith("delivery_event_severity")
            for k in caps))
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

        _watcher, watch = self._watch()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize": True,
                    "gallery_watch_delivery_now":
                        1700000000}))
        self.assertEqual(status, 200)
        posted = json.loads(payload)
        self.assertTrue(posted["plan_only"])
        self.assertEqual(posted["delivery"],
                         "plan_only_no_sender")
        self._claims_false(posted)
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.VERIFY,
                    self.REPORT_PARAM:
                        posted["delivery_report"]}))
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(payload)["valid"])
        for query in (
                {"action": self.DELIVER},
                {"action": self.DELIVER.upper()},
                {"action": "ask",
                 "text": "deliver " + phrase}):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(
                    FakeRequest("GET", query))
            self.assertEqual(caught.exception.status, 405,
                             query)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.VERIFY,
                        self.REPORT_PARAM: "{}"}))
        self.assertEqual(caught.exception.status, 400)
        self.assertIn("POST-only", caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.DELIVER,
                    self.WATCH_PARAM: watch["watch_receipt"],
                    "gallery_watch_delivery_policy":
                        self._policy(),
                    "gallery_watch_delivery_authorize":
                        "true"}))
        self.assertEqual(caught.exception.status, 400)


class TestG883DeliveryAuditAuditWatch(unittest.TestCase):
    """Delivery audit+audit-watch successor stacked on #883.

    Internal test class name abbreviated like _g883_*;
    public action/parameter names follow the chain.
    """

    AUDIT = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit"
    AUDIT_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_verify"
    WATCH = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"
    WATCH_VERIFY = "gallery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_verify"
    REPORT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_report"
    RECEIPT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt"
    AUDIT_PARAM = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_receipt"
    PREFIX = "gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_"
    PREV = "previous_gallery_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch"

    def _deliverer(self):
        return TestG876AuditWatchDelivery()

    def _report(self, sender=None, **kw):
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        kw.setdefault("gallery_watch_delivery_authorize",
                      True)
        if sender is not None:
            kw["delivery_sender"] = sender
            kw["delivery_clock"] = lambda: 1_700_000_000
        report = deliverer._deliver(watch, **kw)
        self.assertTrue(report["ok"], report)
        return deliverer, watch, report

    def _audit(self, report, deliverer=None, watch=None):
        kw = {}
        if watch is not None:
            kw[self.RECEIPT_PARAM] = watch["watch_receipt"]
            kw["gallery_watch_delivery_policy"] = \
                deliverer._policy()
        return world_render(
            action=self.AUDIT,
            **{self.REPORT_PARAM: report}, **kw)

    def _watch(self, audit=None, report=None, **kw):
        return world_render(
            action=self.WATCH,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report}, **kw)

    def test_audit_encode_only_sent_plan_only_recount_verify(self):
        deliverer, watch, report = self._report()
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["ok"], audit)
        self.assertEqual(audit["outcome_counts"],
                         report["outcome_counts"])
        self.assertEqual(audit["envelopes_total"], 2)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)
        self.assertEqual(audit["duplicate_dedupe_keys"], 0)
        self.assertEqual(
            audit["duplicate_cooldown_keys"], 0)
        self.assertIn("suppressed_present",
                      audit["finding_codes"])
        self.assertNotIn(
            "plan_only_sender_hash_present",
            audit["finding_codes"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])
        self.assertFalse(audit["external_send_claimed"])
        self.assertTrue(audit["summary_only"])
        self.assertTrue(audit["plan_only"])
        self.assertTrue(audit["dirty_advisory"])
        self.assertFalse(audit["dirty_advisory_is_gate"])
        self.assertTrue(audit["ack_is_not_fixed"])
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: audit,
               self.REPORT_PARAM: report,
               self.RECEIPT_PARAM: watch["watch_receipt"]},
            gallery_watch_delivery_policy=deliverer._policy())
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["deployed"])
        self.assertFalse(verified["published"])
        self.assertFalse(verified["fixed_claimed"])

    def test_audit_acked_live_sent_clean_ack_not_fixed(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "live",
                    "provider_ref": "prov-9"}
        deliverer, watch, report = self._report(
            sender=sender)
        audit = self._audit(report, deliverer, watch)
        self.assertTrue(audit["clean"], audit["findings"])
        self.assertEqual(audit["acked"], 2)
        self.assertEqual(audit["sent_total"], 2)
        self.assertEqual(audit["plan_only_total"], 0)
        self.assertEqual(audit["ack_rate"], 1.0)
        self.assertEqual(audit["live_acks"], 2)
        self.assertTrue(audit["ack_is_not_fixed"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_forged_claims_critical(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["deployed"] = True
        forged["published"] = True
        forged["external_send_claimed"] = True
        forged["fixed_claimed"] = True
        forged["summary_only"] = False
        forged["dirty_advisory_is_gate"] = True
        forged["plan_only"] = not forged["encode_only"]
        forged["outcome_counts"] = {"acked": 99}
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        for code in ("report_hash_mismatch",
                     "deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "summary_only_mismatch",
                     "dirty_advisory_gate_forged",
                     "plan_only_claim_mismatch",
                     "outcome_counts_mismatch"):
            self.assertIn(code, codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        for code in ("deployed_claim_forged",
                     "published_claim_forged",
                     "external_send_claim_forged",
                     "fixed_claim_forged",
                     "dirty_advisory_gate_forged"):
            self.assertEqual(severities[code], "critical")
        self.assertFalse(audit["clean"])
        self.assertFalse(audit["deployed"])
        self.assertFalse(audit["published"])
        self.assertFalse(audit["fixed_claimed"])

    def test_audit_fixture_as_live_critical_every_poll(self):
        def sender(envelope):
            return {"status": "acked",
                    "evidence_label": "fixture"}
        deliverer = self._deliverer()
        _watcher, watch = deliverer._watch()
        report = deliverer._deliver(
            watch,
            gallery_watch_delivery_policy=deliverer._policy(
                fixture=True),
            gallery_watch_delivery_authorize=True,
            delivery_sender=sender,
            delivery_clock=lambda: 1_700_000_000)
        audit = self._audit(report)
        self.assertEqual(audit["fixture_acks"], 2)
        self.assertEqual(audit["live_acks"], 0)
        self.assertNotIn("fixture_as_live",
                         audit["finding_codes"])
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        for row in forged["receipts"]:
            if row["status"] == "acked":
                row["live"] = True
        dirty = self._audit(forged)
        self.assertIn("fixture_as_live",
                      dirty["finding_codes"])
        watch_out = self._watch(dirty)
        self.assertIn("fixture_as_live",
                      watch_out["event_names"])
        again = self._watch(
            dirty, **{self.PREV: watch_out})
        self.assertIn("fixture_as_live",
                      again["event_names"])

    def test_audit_secret_no_echo_caps_wrong_kind(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["note"] = "token=" + "x" * 24
        audit = self._audit(forged)
        self.assertIn("secret_or_path_present",
                      audit["finding_codes"])
        self.assertNotIn("x" * 24, json.dumps(audit))
        capped = json.loads(json.dumps(
            report["delivery_report"]))
        capped["receipts"] = capped["receipts"] * 200
        refused = self._audit(capped)
        self.assertFalse(refused["ok"])
        self.assertIn("cap", refused["error"])
        self.assertIn("never clamped", refused["error"])
        bad = self._audit({"kind": "nope"})
        self.assertFalse(bad["ok"])
        self.assertIn("PR883", bad["error"])

    def test_audit_dead_letter_partial_sent_plan_recount(self):
        def sender(envelope):
            if envelope["channel"] == "email":
                return {"status": "failed",
                        "evidence_label": "live"}
            return {"status": "acked",
                    "evidence_label": "live"}
        _d, _w, report = self._report(sender=sender)
        audit = self._audit(report)
        self.assertGreaterEqual(
            audit["dead_letter_count"], 1)
        self.assertIn("dead_letter_present",
                      audit["finding_codes"])
        self.assertTrue(audit["partial_delivery"])
        self.assertIn("partial_delivery_present",
                      audit["finding_codes"])
        self.assertEqual(
            audit["sent_total"] +
            audit["plan_only_total"] +
            audit["dead_letter_count"] +
            audit["outcome_counts"].get("nacked", 0) +
            audit["outcome_counts"].get("failed", 0),
            audit["outcomes_total"])

    def test_audit_verify_refuses_forgery_secret(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        forged = json.loads(json.dumps(
            audit["audit_receipt"]))
        forged["clean"] = True
        forged["findings"] = []
        forged["finding_codes"] = []
        forged["fixed_claimed"] = True
        verified = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: forged})
        self.assertFalse(verified["valid"])
        self.assertIn("audit_hash_mismatch",
                      verified["findings"])
        self.assertIn("fixed_claim_forged",
                      verified["findings"])
        self.assertFalse(verified["fixed_claimed"])
        secret = json.loads(json.dumps(
            audit["audit_receipt"]))
        secret["api_key"] = "y" * 24
        refused = world_render(
            action=self.AUDIT_VERIFY,
            **{self.AUDIT_PARAM: secret})
        self.assertFalse(refused["ok"])
        self.assertNotIn("y" * 24, json.dumps(refused))

    def test_watch_baseline_no_change_zero_thresholds_sealed(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        zero = {
            self.PREFIX + "ack_rate_floor": 0,
            self.PREFIX + "ack_rate_drop": 0,
            self.PREFIX + "dead_letter_growth": 0}
        first = self._watch(audit, **zero)
        self.assertTrue(first["ok"], first)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertEqual(first["spec"]["ack_rate_floor"], 0.0)
        self.assertEqual(first["spec"]["ack_rate_drop"], 0.0)
        self.assertEqual(
            first["spec"]["dead_letter_growth"], 0)
        self.assertEqual(
            first["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(first["deployed"])
        self.assertFalse(first["published"])
        self.assertFalse(first["fixed_claimed"])
        second = self._watch(
            audit, **{self.PREV: first}, **zero)
        self.assertEqual(second["event_names"],
                         ["no_change"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: second})
        self.assertTrue(verified["valid"], verified)
        self.assertFalse(verified["fixed_claimed"])
        tampered = json.loads(json.dumps(
            second["watch_receipt"]))
        tampered["spec"]["ack_rate_floor"] = 0.5
        dirty = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: tampered})
        self.assertFalse(dirty["valid"])
        self.assertIn("spec_seal_mismatch",
                      dirty["findings"])
        from_report = self._watch(report=report)
        self.assertEqual(from_report["event_names"],
                         ["baseline"])

    def test_watch_new_finding_resolved_rates(self):
        def ack(envelope):
            return {"status": "acked",
                    "evidence_label": "live"}

        def fail(envelope):
            return {"status": "failed",
                    "evidence_label": "live"}
        _d, _w, clean_report = self._report(sender=ack)
        clean = self._audit(clean_report)
        first = self._watch(clean)
        _d, _w, dirty_report = self._report(sender=fail)
        dirty = self._audit(dirty_report)
        second = self._watch(dirty, **{self.PREV: first})
        self.assertIn("new_finding", second["event_names"])
        self.assertIn("dead_letter_growth",
                      second["event_names"])
        self.assertIn("ack_rate_drop",
                      second["event_names"])
        third = self._watch(clean, **{self.PREV: second})
        self.assertIn("finding_resolved",
                      third["event_names"])

    def test_watch_rung_down_recovered_forged_previous(self):
        rung = self._watch()
        self.assertEqual(rung["event_names"], ["rung_down"])
        self.assertTrue(rung["rung_down"])
        self.assertFalse(rung["deployed"])
        self.assertFalse(rung["published"])
        self.assertFalse(rung["fixed_claimed"])
        _d, _w, report = self._report()
        audit = self._audit(report)
        recovered = self._watch(audit, **{self.PREV: rung})
        self.assertIn("recovered", recovered["event_names"])
        forged = json.loads(json.dumps(
            recovered["watch_receipt"]))
        forged["snapshot"]["acked"] = 99
        out = self._watch(audit, **{self.PREV: forged})
        self.assertIn("rung_down", out["event_names"])
        verified = world_render(
            action=self.WATCH_VERIFY,
            **{self.RECEIPT_PARAM: forged})
        self.assertFalse(verified["valid"])

    def test_watch_spec_caps_refuse_named(self):
        _d, _w, report = self._report()
        audit = self._audit(report)
        for kw in (
                {self.PREFIX + "label": "x" * 81},
                {self.PREFIX + "finding_severities":
                 "critical,bogus"},
                {self.PREFIX + "ack_rate_floor": 2},
                {self.PREFIX + "ack_rate_drop": True},
                {self.PREFIX + "dead_letter_growth": -1}):
            refused = self._watch(audit, **kw)
            self.assertFalse(refused["ok"], kw)
            self.assertIn("refused", refused["error"])

    def test_delivery_keys_rederived_duplicates_plan_only_hash(self):
        _d, _w, report = self._report()
        forged = json.loads(json.dumps(
            report["delivery_report"]))
        forged["envelopes"][0]["dedupe_key"] = "0" * 64
        forged["envelopes"][1]["cooldown_key"] = \
            forged["envelopes"][0]["cooldown_key"]
        forged["sender_hash"] = "a" * 64
        audit = self._audit(forged)
        codes = audit["finding_codes"]
        self.assertIn("delivery_key_mismatch", codes)
        severities = {f["code"]: f["severity"]
                      for f in audit["findings"]}
        self.assertEqual(
            severities["delivery_key_mismatch"],
            "critical")
        self.assertIn("duplicate_delivery_key", codes)
        self.assertGreaterEqual(
            audit["duplicate_cooldown_keys"], 1)
        self.assertIn("plan_only_sender_hash_present",
                      codes)
        self.assertEqual(audit["sent_total"], 0)
        self.assertEqual(audit["plan_only_total"], 2)

    def test_present_or_null_totals_never_zero_filled(self):
        _d, _w, report = self._report()
        stripped = json.loads(json.dumps(
            report["delivery_report"]))
        for key in ("envelopes", "outcomes", "receipts"):
            del stripped[key]
        audit = self._audit(stripped)
        self.assertTrue(audit["ok"], audit)
        for key in ("envelopes_total", "outcomes_total",
                    "receipts_total", "acked",
                    "dead_letter_count", "live_acks",
                    "fixture_acks", "sent_total",
                    "plan_only_total",
                    "duplicate_dedupe_keys",
                    "duplicate_cooldown_keys",
                    "ack_rate"):
            self.assertIsNone(audit[key], key)
        first = self._watch(audit)
        self.assertEqual(first["event_names"], ["baseline"])
        self.assertIsNone(
            first["snapshot"]["dead_letter_count"])
        second = self._watch(audit, **{self.PREV: first})
        self.assertNotIn("dead_letter_growth",
                         second["event_names"])

    def test_plain_describe_endpoint_register_parity(self):
        phrase = self.AUDIT.rsplit("_audit", 1)[0].replace(
            "_", " ")
        self.assertEqual(
            parse_ask("audit " + phrase)["action"],
            self.AUDIT)
        self.assertEqual(
            parse_ask("verify audit " + phrase)["action"],
            self.AUDIT_VERIFY)
        self.assertEqual(
            parse_ask("watch " + phrase + " audit")
            ["action"], self.WATCH)
        self.assertEqual(
            parse_ask("verify watch " + phrase + " audit")
            ["action"], self.WATCH_VERIFY)
        described = world_render(action="describe")
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertIn(action, described["actions"])
        caps_blob = json.dumps(described["caps"])
        self.assertIn("delivery_key_mismatch", caps_blob)
        self.assertIn("fixture_as_live", caps_blob)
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

        _d, _w, report = self._report()
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.AUDIT,
                    self.REPORT_PARAM:
                        report["delivery_report"]}))
        self.assertEqual(status, 200)
        audit = json.loads(payload)
        self.assertTrue(audit["ok"], audit)
        self.assertFalse(audit["fixed_claimed"])
        status, _ctype, payload = \
            handler.h_devon_world_render(FakeRequest(
                "POST", {}, {
                    "action": self.WATCH,
                    self.AUDIT_PARAM:
                        audit["audit_receipt"]}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)
                         ["event_names"], ["baseline"])
        for action, param in (
                (self.AUDIT, self.REPORT_PARAM),
                (self.AUDIT_VERIFY, self.AUDIT_PARAM),
                (self.WATCH, self.AUDIT_PARAM),
                (self.WATCH_VERIFY, self.RECEIPT_PARAM)):
            with self.assertRaises(HttpError) as caught:
                handler.h_devon_world_render(FakeRequest(
                    "GET", {"action": action, param: "{}"}))
            self.assertEqual(caught.exception.status, 400,
                             action)
            self.assertIn("POST-only",
                          caught.exception.message)
        with self.assertRaises(HttpError) as caught:
            handler.h_devon_world_render(FakeRequest(
                "GET", {"action": self.AUDIT.rsplit(
                    "_audit", 1)[0]}))
        self.assertEqual(caught.exception.status, 405)
        import enum
        import sys
        import types
        captured = {}

        class Registry:
            def register(self, name, **kw):
                captured.update(kw)

                def deco(fn):
                    return fn
                return deco
        policy_mod = types.ModuleType("nomorals.core.policy")
        policy_mod.Capability = enum.Enum(
            "Capability", ["MEDIA", "MEM_READ"])
        core = types.ModuleType("nomorals.core")
        core.policy = policy_mod
        saved = {name: sys.modules.get(name) for name in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy_mod
        try:
            kernel.register(Registry())
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        for action in (self.AUDIT, self.AUDIT_VERIFY,
                       self.WATCH, self.WATCH_VERIFY):
            self.assertEqual(
                captured["action_capabilities"][action].name,
                "MEM_READ")
        self.assertIn("stacked on #883",
                      captured["description"])
