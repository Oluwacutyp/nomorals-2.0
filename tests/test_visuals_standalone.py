"""Visuals standalone: caps off by default, dead surfaces revived.

Covers census #11: every former hard cap is an NM_VISUALS_* knob
with 0 = unlimited as the default; codegraph/bridge/profile are
brain-reachable through visuals_action; status is measured; the
render probe produces real PNG bytes; the CLI-ready command body
works without the cmdline wiring.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nomorals.visuals import bridge as bridge_mod
from nomorals.visuals import flight as flight_mod
from nomorals.visuals.annotations import AnnotationBoard
from nomorals.visuals.codegraph import callgraph_scene
from nomorals.visuals.limits import visuals_limits
from nomorals.visuals.standalone import (
    render_probe,
    run_visuals_command,
    visuals_action,
    visuals_status,
)


def _env(**kw):
    clean = {k: v for k, v in os.environ.items()
             if not k.startswith("NM_VISUALS_")}
    clean.update(kw)
    return mock.patch.dict(os.environ, clean, clear=True)


class CapTests(unittest.TestCase):
    def test_no_caps_by_default(self):
        with _env():
            limits = visuals_limits()
            self.assertEqual(limits["capped"], [])
            self.assertEqual(limits["invalid"], [])
            for name, knob in limits["knobs"].items():
                if knob["kind"] == "cap":
                    self.assertTrue(knob["unlimited"], name)

    def test_flight_duration_uncapped_by_default(self):
        with _env():
            long = flight_mod.flight_duration((0.0, 0.0), (1.0, 1.0))
            # diagonal 1468px / 800px/s — past farzaa's hard 1.4 cap
            self.assertGreater(long, 1.4)
            self.assertAlmostEqual(long, 1468.6 / 800, places=2)

    def test_flight_cap_is_owner_opt_in(self):
        with _env(NM_VISUALS_FLIGHT_MAX_DURATION_S="1.4"):
            self.assertAlmostEqual(
                flight_mod.flight_duration((0.0, 0.0), (1.0, 1.0)), 1.4)
        with _env():
            self.assertAlmostEqual(
                flight_mod.flight_duration(
                    (0.0, 0.0), (1.0, 1.0), max_duration_s=0.9), 0.9)
            # explicit 0 = unlimited even against an env cap
        with _env(NM_VISUALS_FLIGHT_MAX_DURATION_S="1.4"):
            self.assertGreater(
                flight_mod.flight_duration(
                    (0.0, 0.0), (1.0, 1.0), max_duration_s=0), 1.4)

    def test_bridge_limits_uncapped_by_default(self):
        with _env():
            self.assertEqual(bridge_mod.max_body_bytes(), 0)
            self.assertEqual(bridge_mod.rate_limit_requests(), 0)
        with _env(NM_VISUALS_BRIDGE_MAX_BODY_BYTES="1048576",
                  NM_VISUALS_BRIDGE_RATE_REQUESTS="600"):
            self.assertEqual(bridge_mod.max_body_bytes(), 1048576)
            self.assertEqual(bridge_mod.rate_limit_requests(), 600)
            self.assertIn("NM_VISUALS_BRIDGE_RATE_REQUESTS",
                          visuals_limits()["capped"])

    def test_bridge_rate_limiter_off_at_zero_on_when_set(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            server = bridge_mod.start_bridge(home=tmp, port=0)
            try:
                port = server.server_address[1]
                self.assertIn(port,
                              bridge_mod.bridge_status(tmp)
                              ["running_ports"])
                for _ in range(50):
                    self.assertFalse(server.rate_limited("127.0.0.1"))
                server.rate_limit = 3
                self.assertFalse(server.rate_limited("10.0.0.9"))
                self.assertFalse(server.rate_limited("10.0.0.9"))
                self.assertFalse(server.rate_limited("10.0.0.9"))
                self.assertTrue(server.rate_limited("10.0.0.9"))
            finally:
                bridge_mod.stop_bridge(server)
            self.assertEqual(
                bridge_mod.bridge_status(tmp)["running_ports"], [])

    def test_annotation_timeout_zero_never_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            board = AnnotationBoard(home=tmp)
            ann = board.create(kind="cursor", x=0.5, y=0.5,
                               timeout_ms=0)
            expired = board.sweep(now=ann.created_at + 10_000)
            self.assertEqual(expired, [])
            self.assertEqual(board.get(ann.id).state, "armed")

    def test_invalid_env_is_reported_not_a_cap(self):
        with _env(NM_VISUALS_BRIDGE_RATE_REQUESTS="banana",
                  NM_VISUALS_FLIGHT_MAX_DURATION_S="-2"):
            limits = visuals_limits()
            self.assertEqual(sorted(limits["invalid"]),
                             ["NM_VISUALS_BRIDGE_RATE_REQUESTS",
                              "NM_VISUALS_FLIGHT_MAX_DURATION_S"])
            self.assertEqual(limits["capped"], [])


class StatusAndProbeTests(unittest.TestCase):
    def test_status_is_measured_and_honest(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            status = visuals_status(tmp)
            self.assertTrue(status["ok"], status["modules"])
            self.assertIn("codegraph", status["modules"])
            # The headless 3D rung exists now: the software
            # rasterizer is the PNG rung for 3D scenes.
            self.assertTrue(
                status["renderers"]["png_scene_3d"]["available"])
            self.assertIn("CDN", status["renderers"]
                          ["live_html_scene_3d"]["honest"])
            self.assertEqual(status["bridge"]["running_ports"], [])
            self.assertEqual(status["limits"]["capped"], [])
            self.assertIn("image_generate",
                          status["imggen_seam"]["delegate_to"])

    def test_render_probe_measures_real_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            probe = render_probe(tmp)
            self.assertTrue(probe["ok"], probe)
            self.assertGreater(probe["png"]["bytes"], 1000)
            self.assertTrue(probe["png"]["signature_ok"])
            self.assertEqual(probe["png"]["dimensions"], (1280, 720))
            self.assertGreater(probe["png"]["ms"], 0)
            self.assertTrue(probe["live_html"]["canvas"])
            self.assertGreater(probe["terminal"]["chars"], 0)
            self.assertTrue(Path(probe["png"]["path"]).is_file())


class RevivedSurfaceTests(unittest.TestCase):
    def _repo(self, root: Path) -> None:
        (root / "a.py").write_text(
            "def foo():\n    return bar()\n\n\n"
            "def bar():\n    return baz()\n\n\n"
            "def baz():\n    return 1\n")
        (root / "b.py").write_text(
            "from a import foo\n\n\ndef main():\n    foo()\n")

    def test_codegraph_depth_bfs_and_unlimited(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            root = Path(tmp) / "repo"
            root.mkdir()
            self._repo(root)
            db = str(Path(tmp) / "g.db")
            one = callgraph_scene(str(root), "a.foo", db_path=db)
            ids1 = {n["id"] for n in one["nodes"]}
            self.assertIn("a.bar", ids1)
            self.assertNotIn("a.baz", ids1)  # depth 1 default
            deep = callgraph_scene(str(root), "a.foo", depth=0,
                                   db_path=db)
            ids_deep = {n["id"] for n in deep["nodes"]}
            self.assertIn("a.baz", ids_deep)  # 0 = until exhausted
            self.assertIn("b.main", ids_deep)

    def test_codegraph_brain_action(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            root = Path(tmp) / "repo"
            root.mkdir()
            self._repo(root)
            # db lands beside the repo by default; keep it in tmp
            result = visuals_action(
                "codegraph", home=tmp, root=str(root), symbol="a.foo",
                depth=2, render=True, target="terminal",
                out_dir=tmp)
            self.assertTrue(result["ok"])
            self.assertGreaterEqual(result["nodes"], 3)
            self.assertEqual(result["render"]["format"], "text")

    def test_profile_and_bridge_brain_actions(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            picked = visuals_action(
                "profile", home=tmp,
                spec={"kind": "scene", "objects": []},
                profile_kind="termux")
            self.assertEqual(picked["target"], "chat")
            started = visuals_action("bridge", home=tmp, verb="start",
                                     port=0)
            try:
                self.assertTrue(started["running"])
                self.assertTrue(started["token_fingerprint"])
            finally:
                stopped = visuals_action("bridge", home=tmp,
                                         verb="stop")
            self.assertEqual(stopped["running_ports"], [])

    def test_unknown_action_refuses_honestly(self):
        with self.assertRaises(ValueError):
            visuals_action("teleport")

    def test_brain_tools_register_and_round_trip(self):
        from nomorals.tools import visuals_standalone as tool_mod
        from nomorals.tools.registry import ToolRegistry

        with tempfile.TemporaryDirectory() as tmp, _env():
            registry = ToolRegistry(enforce=False)
            tool_mod.register(registry)
            self.assertIn("visuals_status", registry.names())
            self.assertIn("visuals_action", registry.names())
            outcome = registry.call("visuals_action", action="profile",
                                    spec={"kind": "diagram",
                                          "nodes": [{"id": "a"}]})
            self.assertTrue(outcome.ok, outcome.error)
            self.assertEqual(outcome.value["target"], "chat")


class CliReadyTests(unittest.TestCase):
    def test_status_probe_profile_commands(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            status = run_visuals_command(["status"], home=tmp)
            self.assertEqual(status["exit_code"], 0, status["text"])
            self.assertIn("caps: none", status["text"])
            as_json = run_visuals_command(["status", "--json"],
                                          home=tmp)
            self.assertTrue(json.loads(as_json["text"])["ok"])
            probe = run_visuals_command(
                ["probe", "--out-dir", tmp], home=tmp)
            self.assertEqual(probe["exit_code"], 0, probe["text"])
            self.assertIn("probe png:", probe["text"])
            profile = run_visuals_command(["profile", "scene"],
                                          home=tmp)
            self.assertIn("target=chat", profile["text"])
            bad = run_visuals_command(["nope"], home=tmp)
            self.assertEqual(bad["exit_code"], 2)

    def test_render_demo_and_codegraph_commands(self):
        with tempfile.TemporaryDirectory() as tmp, _env():
            render = run_visuals_command(
                ["render", "--demo", "--target", "chat",
                 "--out-dir", tmp], home=tmp)
            self.assertEqual(render["exit_code"], 0, render["text"])
            self.assertTrue(Path(render["data"]["path"]).is_file())
            root = Path(tmp) / "repo"
            root.mkdir()
            (root / "a.py").write_text(
                "def foo():\n    return bar()\n\n\n"
                "def bar():\n    return 1\n")
            graph = run_visuals_command(
                ["codegraph", str(root), "a.foo", "--depth", "0"],
                home=tmp)
            self.assertEqual(graph["exit_code"], 0, graph["text"])
            self.assertIn("nodes", graph["text"])


if __name__ == "__main__":
    unittest.main()
