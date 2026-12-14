"""Headless 3D — Clicky headless-3D round.

Verifies what the verification found missing and what this round
built, by running it:

- the software rasterizer draws real 3D PNGs headlessly
  (deterministic, offline, all six primitive types);
- the Chromium rung screenshots the real three.js page
  headlessly (fidelity, not deterministic);
- ``render_scene``/``render_png`` no longer refuse 3D scenes;
- the render → perceive → understand loop reads the render and
  reasons from it, with and without a vision model;
- the media seams (motion-studio 3D diagrams, the edit-engine
  software3d rung, cover video with a 3D backdrop) compose;
- the ``nm visuals 3d`` / probe CLI verbs work.

Chromium tests skip when no Chromium binary is cached — the
rung is honest about that, and the suite must not fail on a
host without it.
"""

from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from nomorals.visuals.chromium3d import (
    Chromium3DError,
    probe_chromium,
    render_scene_chromium,
)
from nomorals.visuals.raster3d import (
    Raster3DError,
    default_3d_spec,
    render_scene_image,
    render_scene_png,
)
from nomorals.visuals.render import render_png, render_scene
from nomorals.visuals.spec import SceneSpecError
from nomorals.visuals.understand import (
    analyse_png,
    spatial_notes,
    understand_scene,
)

CHROMIUM_AVAILABLE = bool(probe_chromium().get("available"))

#: One shared vendor cache for the Chromium tests — downloaded
#: once per machine, reused afterwards (the rung's own doctrine).
_TEST_VENDOR = Path(tempfile.gettempdir()) / "clicky3d-test-vendor"


def _ensure_test_vendor() -> None:
    from nomorals.visuals.chromium3d import ensure_motion_vendor

    os.environ["NM_VISUALS_3D_VENDOR_DIR"] = str(_TEST_VENDOR)
    result = ensure_motion_vendor(download=True)
    if not result["complete"]:
        raise unittest.SkipTest(
            "the pinned motion scripts could not be downloaded: "
            + "; ".join(result["missing"]))


def _scene(**overrides):
    spec = {"kind": "scene", "title": "test 3d",
            "objects": [{"type": "box", "size": [1, 1, 1],
                         "position": [0, 1, 0], "color": "#ffcc33"}]}
    spec.update(overrides)
    return spec


def _png_dimensions(data: bytes):
    if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    return struct.unpack(">II", data[16:24])


def _warm_pixels(path: Path) -> int:
    """Pixels that read as the lit gold box (three.js or software)."""
    from PIL import Image

    with Image.open(path) as image:
        image = image.convert("RGB")
        return sum(1 for r, g, b in image.getdata()
                   if r > 110 and g > 80 and b < 150 and r - b > 40)


def _non_background_fraction(path: Path) -> float:
    from PIL import Image

    with Image.open(path) as image:
        image = image.convert("RGB")
        data = list(image.getdata())
    background = (16, 16, 24)
    return sum(1 for px in data if px != background) / len(data)


class SoftwareRasterizerTests(unittest.TestCase):
    def test_default_scene_renders_a_real_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.png"
            record = render_scene_png(default_3d_spec(), str(path),
                                      size=(640, 360))
            data = path.read_bytes()
            self.assertEqual(_png_dimensions(data), (640, 360))
            self.assertGreater(len(data), 1000)
            self.assertEqual(record["engine"], "software")
            self.assertTrue(record["deterministic"])
            self.assertGreater(_non_background_fraction(path), 0.2)
            self.assertGreater(_warm_pixels(path), 1000)

    def test_render_is_byte_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.png"
            second = Path(tmp) / "b.png"
            render_scene_png(default_3d_spec(), str(first),
                             size=(640, 360), t=0.0)
            render_scene_png(default_3d_spec(), str(second),
                             size=(640, 360), t=0.0)
            first_hash = hashlib.sha256(first.read_bytes()).hexdigest()
            second_hash = hashlib.sha256(second.read_bytes()).hexdigest()
            self.assertEqual(first_hash, second_hash)

    def test_spin_time_changes_the_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "a.png"
            second = Path(tmp) / "b.png"
            spec = {"camera": {"position": [0, 3, 8], "fov": 50},
                    "background": "#101018",
                    "objects": [{"type": "box", "size": [1.6, 1.6, 1.6],
                                 "position": [0, 1.2, 0],
                                 "color": "#ffcc33",
                                 "spin": {"x": 0.2, "y": 0.6, "z": 0}}]}
            render_scene_png(spec, str(first), size=(640, 360), t=0.0)
            render_scene_png(spec, str(second), size=(640, 360), t=1.0)
            self.assertNotEqual(first.read_bytes(), second.read_bytes())

    def test_all_six_primitive_types_render_visible(self):
        spec = {"camera": {"position": [0, 3, 9], "fov": 50},
                "background": "#101018",
                "objects": [
                    {"type": "box", "size": [1, 1, 1],
                     "position": [-3, 1, 0], "color": "#ffcc33"},
                    {"type": "sphere", "size": 1.0,
                     "position": [-1.5, 1, 0], "color": "#38BDF8"},
                    {"type": "plane", "size": [12, 12],
                     "position": [0, 0, 0], "rotation": [-1.5708, 0, 0],
                     "color": "#1c1c28"},
                    {"type": "cylinder", "size": [0.7, 2.0],
                     "position": [0, 1, 0], "color": "#F472B6"},
                    {"type": "torus", "size": [0.8, 0.25],
                     "position": [1.8, 1, 0], "color": "#A3E635"},
                    {"type": "cone", "size": 1.0,
                     "position": [3.2, 1, 0], "color": "#FB923C"},
                ]}
        result = render_scene_image(spec, (640, 360))
        self.assertEqual(len(result["objects"]), 6)
        for obj in result["objects"]:
            with self.subTest(obj=obj["type"]):
                self.assertTrue(obj["visible"], obj)
                self.assertGreater(obj["pixels"], 0)
                self.assertIsNotNone(obj["box"])

    def test_empty_objects_refuse_by_validation(self):
        with self.assertRaises(Raster3DError):
            render_scene_image({"camera": {"position": [0, 3, 8]},
                                "background": "#101018", "objects": []},
                               (320, 180))

    def test_particles_render_with_an_honest_note(self):
        spec = default_3d_spec()
        spec["particles"] = {"rate": 40, "life": [0.8, 1.6],
                             "speed": 2.0, "size": 0.25,
                             "color": "#ffcc33", "position": [0, 0.2, 0],
                             "shape": "cone", "max": 500,
                             "looping": True, "duration": 2.0}
        result = render_scene_image(spec, (640, 360))
        self.assertTrue(any("particles skipped" in note
                            for note in result["notes"]))
        self.assertTrue(result["objects"][0]["visible"])

    def test_behind_camera_object_is_reported_invisible(self):
        spec = {"camera": {"position": [0, 3, 8], "fov": 50},
                "background": "#101018",
                "objects": [
                    {"type": "box", "size": [1, 1, 1],
                     "position": [0, 1, 0], "color": "#ffcc33"},
                    {"type": "sphere", "size": 1.0,
                     "position": [0, 3, 12], "color": "#38BDF8"},
                ]}
        result = render_scene_image(spec, (640, 360))
        self.assertTrue(result["objects"][0]["visible"])
        self.assertFalse(result["objects"][1]["visible"])

    def test_pixel_cap_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("NM_VISUALS_3D_MAX_PIXELS")
            os.environ["NM_VISUALS_3D_MAX_PIXELS"] = "100"
            try:
                with self.assertRaises(Raster3DError):
                    render_scene_png(default_3d_spec(),
                                     str(Path(tmp) / "x.png"),
                                     size=(640, 360))
            finally:
                if old is None:
                    del os.environ["NM_VISUALS_3D_MAX_PIXELS"]
                else:
                    os.environ["NM_VISUALS_3D_MAX_PIXELS"] = old
            # 0 (the default) means unlimited — the same render works.
            render_scene_png(default_3d_spec(),
                             str(Path(tmp) / "x.png"), size=(640, 360))


@unittest.skipUnless(CHROMIUM_AVAILABLE,
                     "no Chromium binary in the Playwright cache")
class ChromiumRungTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _ensure_test_vendor()

    def test_probe_names_the_binary(self):
        probe = probe_chromium()
        self.assertTrue(probe["available"])
        self.assertTrue(Path(probe["binary"]).is_file())

    def test_default_scene_screenshots_for_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_budget = os.environ.get(
                "NM_VISUALS_3D_CHROMIUM_BUDGET_MS")
            os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"] = "2500"
            try:
                path = Path(tmp) / "chromium.png"
                record = render_scene_chromium(
                    default_3d_spec(), str(path), size=(640, 360))
            finally:
                if old_budget is None:
                    del os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"]
                else:
                    os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"] = \
                        old_budget
            data = path.read_bytes()
            self.assertEqual(_png_dimensions(data), (640, 360))
            self.assertEqual(record["engine"], "chromium")
            self.assertFalse(record["deterministic"])
            self.assertGreater(_non_background_fraction(path), 0.1)
            self.assertGreater(_warm_pixels(path), 100)

    def test_missing_binary_refuses_honestly(self):
        with self.assertRaises(Chromium3DError):
            render_scene_chromium(_scene(), "/tmp/never.png",
                                  binary="/nonexistent/chrome")

    def test_bad_spec_refuses(self):
        with self.assertRaises(Chromium3DError):
            render_scene_chromium({"kind": "diagram", "nodes": [
                {"id": "a"}]}, "/tmp/never.png")


class RenderWiringTests(unittest.TestCase):
    def test_render_scene_3d_auto_is_png_now(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = render_scene(_scene(), target="auto", out_dir=tmp)
            self.assertEqual(record["target"], "chat")
            self.assertEqual(record["format"], "png")
            self.assertEqual(record["render_engine"], "software")
            self.assertTrue(record["deterministic"])
            self.assertTrue(Path(record["path"]).is_file())
            self.assertEqual(len(record["objects_3d"]), 1)
            self.assertTrue(record["objects_3d"][0]["visible"])
            self.assertIsNotNone(record["objects_3d"][0]["box"])

    def test_render_png_3d_no_longer_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = render_png(_scene(), Path(tmp) / "x.png")
            self.assertTrue(Path(path).is_file())

    def test_render_scene_3d_live_still_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = render_scene(_scene(), target="live", out_dir=tmp)
            self.assertEqual(record["format"], "html")
            self.assertIn("three", Path(record["path"]).read_text(
                encoding="utf-8"))

    def test_unknown_engine_refuses(self):
        with tempfile.TemporaryDirectory() as tmp, \
                self.assertRaises(SceneSpecError):
            render_scene(_scene(), target="chat", out_dir=tmp,
                         engine="nope")

    @unittest.skipUnless(CHROMIUM_AVAILABLE,
                         "no Chromium binary in the Playwright cache")
    def test_render_scene_3d_chromium_engine(self):
        _ensure_test_vendor()
        with tempfile.TemporaryDirectory() as tmp:
            old_budget = os.environ.get(
                "NM_VISUALS_3D_CHROMIUM_BUDGET_MS")
            os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"] = "2500"
            try:
                record = render_scene(
                    _scene(), target="chat", out_dir=tmp,
                    size=(640, 360), engine="chromium")
            finally:
                if old_budget is None:
                    del os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"]
                else:
                    os.environ["NM_VISUALS_3D_CHROMIUM_BUDGET_MS"] = \
                        old_budget
            self.assertEqual(record["render_engine"], "chromium")
            self.assertFalse(record["deterministic"])
            self.assertTrue(Path(record["path"]).is_file())


class UnderstandLoopTests(unittest.TestCase):
    def test_structural_understanding_without_a_vision_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = understand_scene(
                {"kind": "scene", "title": "demo",
                 **default_3d_spec()},
                out_dir=tmp, size=(640, 360))
            self.assertTrue(result["ok"])
            self.assertTrue(Path(result["render"]["path"]).is_file())
            text = result["understanding"]
            self.assertIn("gold", text.lower())
            self.assertIn("box", text)
            self.assertIn("plane", text)
            self.assertFalse(result["vision"]["available"])
            self.assertIn("no vision", result["vision"]["reason"])
            self.assertGreater(
                result["perception"]["pixels"]
                ["non_background_fraction"], 0.2)

    def test_vision_callable_joins_the_understanding(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen: dict[str, Any] = {}

            def fake_describe(data: bytes, prompt: str) -> str:
                seen["bytes"] = len(data)
                seen["prompt"] = prompt
                return "a gold box floats above a dark plane"

            result = understand_scene(
                {"kind": "scene", "title": "demo",
                 **default_3d_spec()},
                out_dir=tmp, size=(640, 360),
                vision_describe=fake_describe)
            self.assertTrue(result["vision"]["available"])
            self.assertIn("gold box floats", result["vision"]["text"])
            self.assertIn("gold box floats", result["understanding"])
            self.assertGreater(seen["bytes"], 1000)

    def test_vision_failure_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            def broken(_data: bytes, _prompt: str) -> str:
                raise RuntimeError("no provider configured")

            result = understand_scene(
                {"kind": "scene", "title": "demo",
                 **default_3d_spec()},
                out_dir=tmp, size=(640, 360),
                vision_describe=broken)
            self.assertTrue(result["ok"])
            self.assertFalse(result["vision"]["available"])
            self.assertIn("no provider", result["vision"]["reason"])

    def test_analyse_png_measures_the_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.png"
            render_scene_png(default_3d_spec(), str(path),
                             size=(640, 360))
            analysis = analyse_png(path)
            self.assertEqual(analysis["size"], [640, 360])
            self.assertEqual(analysis["background"], "#101018")
            self.assertGreater(analysis["non_background_fraction"], 0.2)
            self.assertGreater(analysis["distinct_colours"], 3)

    def test_spatial_notes_name_the_invisible(self):
        notes = spatial_notes([
            {"type": "box", "color": "#ffcc33", "visible": True,
             "box": [0.42, 0.19, 0.58, 0.48], "mean_depth": 6.0},
            {"type": "sphere", "color": "#38BDF8", "visible": False,
             "box": None, "mean_depth": 0.0},
        ])
        self.assertTrue(any("not visible" in note for note in notes))
        self.assertTrue(any("centre" in note for note in notes))


class MediaSeamTests(unittest.TestCase):
    def test_motion_studio_3d_frame_is_deterministic(self):
        from nomorals.media.motion_studio.diagram3d import (
            frame_image_3d,
            render_3d_still,
        )

        design = {"kind": "scene", "title": "diagram",
                  **default_3d_spec()}
        first = frame_image_3d(design, (640, 360), t=0.0)
        second = frame_image_3d(design, (640, 360), t=0.0)
        self.assertEqual(first.size, (640, 360))
        self.assertEqual(first.tobytes(), second.tobytes())
        with tempfile.TemporaryDirectory() as tmp:
            record = render_3d_still(design, Path(tmp) / "still.png",
                                     size=(640, 360))
            self.assertTrue(record["deterministic"])
            self.assertTrue(Path(record["path"]).is_file())

    def test_motion_studio_3d_frame_accepts_a_bare_spec(self):
        from nomorals.media.motion_studio.diagram3d import frame_image_3d

        image = frame_image_3d(default_3d_spec(), (320, 180))
        self.assertEqual(image.size, (320, 180))

    def test_software3d_rung_is_registered_and_deterministic(self):
        from nomorals.media.edit_engine import (
            get_renderer,
            registered_renderers,
        )
        from nomorals.media.edit_engine.scene3d import (
            Camera,
            Light,
            Material,
            Mesh,
            Scene3D,
            SceneNode,
            Transform,
        )

        self.assertIn("software3d", registered_renderers())
        renderer = get_renderer("software3d")
        self.assertTrue(renderer.capabilities().deterministic)
        self.assertTrue(renderer.probe().available)
        scene = Scene3D(
            title="rung",
            nodes=[
                SceneNode(name="box",
                          transform=Transform(position=(0, 1, 0)),
                          mesh=Mesh(kind="primitive", primitive="cube",
                                    params={"size": 1.0}),
                          material="gold"),
                SceneNode(name="floor",
                          mesh=Mesh(kind="primitive", primitive="plane",
                                    params={"size": 10.0}),
                          material="dark"),
                SceneNode(name="sun",
                          transform=Transform(position=(5, 8, 4)),
                          light=Light(kind="directional",
                                      intensity=1.2)),
                SceneNode(name="lamp",
                          transform=Transform(position=(0, 3, 2)),
                          light=Light(kind="point", intensity=12.0)),
            ],
            cameras={"main": Camera(
                transform=Transform(position=(0, 3, 8)))},
            active_camera="main",
            materials={
                "gold": Material(color=(1.0, 0.8, 0.2)),
                "dark": Material(color=(0.1, 0.1, 0.16)),
            },
            output={"width": 640, "height": 360, "fps": 30})
        with tempfile.TemporaryDirectory() as tmp:
            record = renderer.render_frames(
                scene, frames=[0, 1], workdir=tmp)
            self.assertEqual(record["pattern"], "f_%04d.png")
            self.assertEqual(record["frames"], [0, 1])
            self.assertTrue(record["deterministic"])
            for frame in (0, 1):
                frame_path = (Path(record["frames_dir"])
                              / f"f_{frame:04d}.png")
                self.assertTrue(frame_path.is_file())
                self.assertEqual(
                    _png_dimensions(frame_path.read_bytes()),
                    (640, 360))

    def test_software3d_conversion_names_its_skips(self):
        from nomorals.media.edit_engine.render3d_software import (
            scene3d_to_motion_spec,
        )
        from nomorals.media.edit_engine.scene3d import (
            Camera,
            Light,
            Material,
            Mesh,
            Scene3D,
            SceneNode,
            Transform,
        )

        scene = Scene3D(
            title="skips",
            nodes=[
                SceneNode(name="tri",
                          mesh=Mesh(kind="explicit",
                                    vertices=[(0, 0, 0), (1, 0, 0),
                                              (0, 1, 0)],
                                    faces=[(0, 1, 2)]),
                          material="paint"),
                SceneNode(name="spot",
                          transform=Transform(position=(0, 4, 2)),
                          light=Light(kind="spot", intensity=8.0,
                                      spot_angle=30.0)),
                SceneNode(name="box",
                          mesh=Mesh(kind="primitive", primitive="cube",
                                    params={"size": 1.0}),
                          material="paint"),
            ],
            cameras={"main": Camera(
                transform=Transform(position=(0, 3, 8)))},
            active_camera="main",
            materials={"paint": Material(color=(1.0, 0.8, 0.2))})
        converted = scene3d_to_motion_spec(scene, 0)
        self.assertEqual(len(converted["objects"]), 1)
        self.assertTrue(any("explicit meshes" in note
                            for note in converted["notes"]))
        self.assertTrue(any("spot" in note
                            for note in converted["notes"]))

    def test_cover_video_uses_a_3d_diagram_backdrop(self):
        import shutil

        if shutil.which("ffmpeg") is None:
            self.skipTest("ffmpeg is not on PATH")
        from nomorals.media.cover_video import render_cover_video

        with tempfile.TemporaryDirectory() as tmp:
            tone = Path(tmp) / "tone.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                 "-i", "sine=frequency=440:duration=2",
                 str(tone)],
                check=True, capture_output=True, timeout=60)
            out = Path(tmp) / "cover.mp4"
            report = render_cover_video(
                str(tone), str(out), title="Tone", artist="Test",
                scene_spec={"kind": "scene", "title": "cover",
                            **default_3d_spec()},
                seconds=1.0, size=256, fps=8)
            self.assertTrue(report.ok, report.error)
            self.assertEqual(report.artwork, "diagram3d")
            self.assertGreater(out.stat().st_size, 0)


class CliTests(unittest.TestCase):
    def test_visuals_3d_cli_renders_headlessly(self):
        from nomorals.visuals.standalone import run_visuals_command

        with tempfile.TemporaryDirectory() as tmp:
            result = run_visuals_command(
                ["3d", "--out-dir", tmp], home=tmp)
            self.assertEqual(result["exit_code"], 0, result)
            self.assertIn("PNG snapshot written", result["text"])
            self.assertTrue(Path(result["data"]["path"]).is_file())

    def test_visuals_3d_cli_understand(self):
        from nomorals.visuals.standalone import run_visuals_command

        with tempfile.TemporaryDirectory() as tmp:
            result = run_visuals_command(
                ["3d", "--understand", "--out-dir", tmp], home=tmp)
            self.assertEqual(result["exit_code"], 0, result)
            self.assertIn("box", result["text"])
            self.assertIn("plane", result["text"])

    def test_visuals_probe_covers_the_3d_rung(self):
        from nomorals.visuals.standalone import render_probe

        with tempfile.TemporaryDirectory() as tmp:
            probe = render_probe(tmp)
            self.assertTrue(probe["ok"], probe)
            self.assertTrue(probe["png_3d"]["signature_ok"])
            self.assertEqual(probe["png_3d"]["dimensions"], (1280, 720))
            self.assertTrue(probe["png_3d"]["deterministic"])


if __name__ == "__main__":
    unittest.main()
