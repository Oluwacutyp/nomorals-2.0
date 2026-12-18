"""Slice 46 (slice-11 media leftovers).

Covers the four slice-46 items, each test naming the gap it proves:

1. Artist craft CLI — the ``artist`` brain tool and the /artist chat
   verb existed, but ``nm artist`` / ``nm media artist`` did not
   (argparse: invalid choice). The CLI is a thin dispatch over the
   same tool; create/list/compose run end to end here.
2. Directed ``expression_edit`` — gated on LivePortrait+torch with
   "No CPU fallback exists". The parametric CPU warp
   (``param-expression(<name>)``) now reshapes mouth/brows/eyes
   with numpy+PIL; the neural path stays honestly refused.
3. Imggen torch gates — census pinned (honest ImgGenError at
   import/call), plus the two real holes: ``ImageFolderDataset``
   was None (TypeError, not ImgGenError) and there was no
   non-torch path for a generate at all — now
   ``Studio.defer_generate`` / ``deferred_jobs`` / ``run_deferred``
   / ``cancel_deferred`` (+ ``nm imggen defer`` / ``deferred``).
4. SDXL ``controlnets == {}`` — the adapter returned {} exactly
   like a native pipeline with none attached, while FLUX had no
   ``controlnets`` at all. Now: native {} = "supported, none
   attached" (``controlnets_supported`` True); every Studio
   adapter returns None = "control not supported"
   (``controlnets_supported`` False).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import numpy as np
import pytest
from PIL import Image, ImageDraw

from nomorals.media.imggen import ImgGenError


def _synthetic_face(path: str | None = None) -> Image.Image:
    """A drawable face: skin field, dark eyes, dark mouth."""
    img = Image.new("RGB", (200, 240), (214, 170, 130))
    draw = ImageDraw.Draw(img)
    draw.ellipse([70, 80, 90, 92], fill=(30, 20, 15))
    draw.ellipse([110, 80, 130, 92], fill=(30, 20, 15))
    draw.ellipse([88, 165, 112, 178], fill=(120, 40, 40))
    if path:
        img.save(path)
    return img


def _face_box() -> tuple[float, float, float, float]:
    return (0.2, 0.1, 0.8, 0.95)


# ── shared fakes ──────────────────────────────────────────────────────


def _registry(context: SimpleNamespace) -> SimpleNamespace:
    fns: dict[str, Any] = {}

    def register(name: str, **kw: Any) -> Any:
        def deco(fn: Any) -> Any:
            fns[name] = fn
            return fn
        return deco

    return SimpleNamespace(context=context, register=register, fns=fns)


class _FakeTools:
    """register_builtins() → a .call() over really-registered tools."""

    def __init__(self, fns: dict[str, Any]) -> None:
        self.fns = fns

    def register_builtins(self) -> "_FakeTools":
        return self

    def call(self, name: str, /, actor: str = "cli",
             **kwargs: Any) -> SimpleNamespace:
        # `name` is positional-only, like the real ToolRegistry.call
        # — the artist tool's own `name=` kwarg must not collide.
        fn = self.fns[name]
        try:
            value = fn(**kwargs)
        except Exception as exc:  # noqa: BLE001 — the CLI sees it as a failure
            return SimpleNamespace(
                ok=False, error=SimpleNamespace(message=str(exc)))
        return SimpleNamespace(ok=True, value=value)


def _artist_context(root: str) -> tuple[SimpleNamespace, dict[str, Any]]:
    context = SimpleNamespace(
        settings=SimpleNamespace(home_path=root), tools=None)
    reg = _registry(context)
    import nomorals.tools.artist as artist_mod

    artist_mod.register(reg)
    context.tools = _FakeTools(reg.fns)
    return context, reg.fns


# ── 1. artist craft CLI ───────────────────────────────────────────────


class ArtistCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="s46-artist-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.context, _ = _artist_context(self.root)

    def _parse(self, argv):
        from nomorals.cmdline.parser import _parser

        return _parser().parse_args(argv)

    def _run(self, argv):
        from nomorals.cmdline.commands.media import _cmd_artist

        args = self._parse(argv)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = _cmd_artist(args, self.context)
        return code, buf.getvalue()

    def test_top_level_and_media_spellings_parse(self):
        args = self._parse(["artist", "create", "Rooftop", "at", "dusk"])
        self.assertEqual(args.artist_action, "create")
        self.assertEqual(args.title, ["Rooftop", "at", "dusk"])
        args = self._parse(["media", "artist", "status"])
        self.assertEqual(args.media_action, "artist")
        self.assertEqual(args.artist_action, "status")
        args = self._parse(["artist", "shot", "abc", "intro",
                            "--mode", "talk", "--duration", "4"])
        self.assertEqual(args.mode, "talk")
        self.assertEqual(args.duration_s, 4.0)
        args = self._parse(["artist", "generate", "abc",
                            "--prompt", "sunset"])
        self.assertEqual(args.prompt, "sunset")

    def test_create_list_show_compose_end_to_end(self):
        code, out = self._run(["artist", "create", "Rooftop at dusk"])
        self.assertEqual(code, 0, out)
        self.assertIn("scene created:", out)
        scene_id = out.split("scene created: ")[1].split(" ")[0]
        code, out = self._run(["artist", "list"])
        self.assertEqual(code, 0, out)
        self.assertIn("Rooftop at dusk", out)
        self.assertIn(scene_id[:8], out)
        code, out = self._run(["artist", "show", scene_id])
        self.assertEqual(code, 0, out)
        self.assertIn("Rooftop at dusk", out)
        code, out = self._run(["artist", "compose", scene_id])
        self.assertEqual(code, 0, out)
        self.assertIn("compose:", out)
        pngs = list(Path(self.root, "artist", "renders").glob("*.png"))
        self.assertTrue(pngs, out)
        self.assertGreater(pngs[0].stat().st_size, 100)

    def test_layer_pose_camera_location_stage_shot(self):
        _, out = self._run(["artist", "create", "Studio"])
        scene_id = out.split("scene created: ")[1].split(" ")[0]
        code, out = self._run(["artist", "layer", scene_id, "text",
                               "--name", "greeting", "--text", "hello",
                               "--x", "10"])
        self.assertEqual(code, 0, out)
        # posing needs a character first — the character action is
        # what makes pose/stage-with-character reachable at all.
        code, out = self._run(["artist", "character", scene_id, "hero",
                               "--pose", "neutral"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "pose", scene_id, "hero",
                               "standing"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "camera", scene_id,
                               "--fov", "50"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "location", scene_id, "Rooftop",
                               "--notes", "dusk"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "stage", scene_id, "hero",
                               "--depth", "2"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "shot", scene_id, "intro",
                               "--mode", "motion", "--duration", "3",
                               "--prompt", "dusk skyline"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "show", scene_id, "--json"])
        data = json.loads(out)
        self.assertEqual(len(data["scene"]["layers"]), 1)
        self.assertEqual(len(data["scene"]["shots"]), 1)

    def test_status_names_the_rungs(self):
        code, out = self._run(["artist", "status"])
        self.assertEqual(code, 0, out)
        data = json.loads(out)
        self.assertIn("imggen", data["capabilities"])
        self.assertIn("videogen", data["capabilities"])
        self.assertFalse(data["capabilities"]["imggen"]["available"])

    def test_unknown_scene_is_an_error_not_silence(self):
        code, out = self._run(["artist", "show", "no-such-scene"])
        self.assertEqual(code, 1)
        code, out = self._run(["artist", "create", "x", "--json"])
        self.assertEqual(code, 0)

    def test_bad_joints_json_is_usage_error(self):
        _, out = self._run(["artist", "create", "Joints"])
        scene_id = out.split("scene created: ")[1].split(" ")[0]
        from nomorals.cmdline.commands.media import _cmd_artist

        args = self._parse(["artist", "pose", scene_id, "hero",
                            "standing", "--joints", "{not json"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = _cmd_artist(args, self.context)
        self.assertEqual(code, 2)

    def test_character_action_reachable_and_pose_needs_one(self):
        _, out = self._run(["artist", "create", "Needs cast"])
        scene_id = out.split("scene created: ")[1].split(" ")[0]
        code, _ = self._run(["artist", "pose", scene_id, "ghost",
                             "standing"])
        self.assertEqual(code, 1)  # no such character — honest refusal
        code, out = self._run(["artist", "character", scene_id, "ghost"])
        self.assertEqual(code, 0, out)
        code, out = self._run(["artist", "pose", scene_id, "ghost",
                               "standing"])
        self.assertEqual(code, 0, out)
        code, _ = self._run(["artist", "character", scene_id, "ghost"])
        self.assertEqual(code, 1)  # duplicate name refused

    def test_chat_artist_character_verb(self):
        from nomorals.agents.partner.runtime_meta import RuntimeMetaMixin

        context, _ = _artist_context(self.root)
        calls: list[dict[str, Any]] = []

        class _Host(RuntimeMetaMixin):
            pass

        host = _Host()
        host.context = context
        # create through the chat verb, then add + pose a character
        reply = host._control_artist("create Chat scene", None)
        self.assertIn("created", reply)
        scene_id = reply.split("created: ")[1].split(" ")[0]
        reply = host._control_artist(f"character {scene_id} hero", None)
        self.assertIn("added to scene", reply)
        reply = host._control_artist(f"pose {scene_id} hero standing",
                                     None)
        self.assertIn("posed 'standing'", reply)

    def test_media_artist_routes_through_cmd_media(self):
        from nomorals.cmdline.commands.media import _cmd_media

        args = self._parse(["media", "artist", "list"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = _cmd_media(args, self.context)
        self.assertEqual(code, 0)
        self.assertIn("no artist scenes yet", buf.getvalue())


# ── 2. directed expression_edit fallback ──────────────────────────────


class ExpressionFallbackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.img = _synthetic_face()
        self.box = _face_box()

    def test_status_reports_parametric_fallback(self):
        from nomorals.media.directed import ai_edit as ae

        st = ae.expression_status()
        self.assertFalse(st["available"])  # no torch / no LivePortrait here
        self.assertTrue(st["parametric"]["available"])
        for name in ("smile", "surprise", "anger"):
            self.assertIn(name, st["parametric"]["expressions"])

    def test_every_named_expression_changes_pixels(self):
        from nomorals.media.directed import ai_edit as ae

        base = np.asarray(self.img).astype(int)
        for name in ("smile", "grin", "laugh", "frown", "sad",
                     "surprise", "anger", "disgust"):
            out, backend = ae.expression_edit(
                self.img, None, expression=name, face_box=self.box)
            self.assertEqual(backend, f"param-expression({name})")
            self.assertEqual(out.size, self.img.size)
            diff = np.abs(np.asarray(out).astype(int) - base).sum()
            self.assertGreater(diff, 0, name)

    def test_intensity_zero_is_unchanged_but_labelled(self):
        from nomorals.media.directed import ai_edit as ae

        out, backend = ae.expression_edit(
            self.img, None, expression="smile", intensity=0,
            face_box=self.box)
        self.assertIn("intensity 0", backend)
        self.assertEqual(np.asarray(out).tolist(),
                         np.asarray(self.img).tolist())

    def test_pixel_face_box_and_aliases(self):
        from nomorals.media.directed import ai_edit as ae

        out, backend = ae.expression_edit(
            self.img, None, expression="happy",
            face_box=(40, 24, 160, 228))
        self.assertEqual(backend, "param-expression(smile)")
        out, backend = ae.expression_edit(
            self.img, None, expression="shocked", face_box=self.box)
        self.assertEqual(backend, "param-expression(surprise)")

    def test_unknown_expression_is_a_named_refusal(self):
        from nomorals.media.directed import ai_edit as ae
        from nomorals.media.errors import ModelUnavailable

        with self.assertRaises(ModelUnavailable) as ctx:
            ae.expression_edit(self.img, None, expression="ecstatic",
                               face_box=self.box)
        self.assertIn("unknown expression", str(ctx.exception))

    def test_no_expression_and_no_source_is_a_named_refusal(self):
        from nomorals.media.directed import ai_edit as ae
        from nomorals.media.errors import ModelUnavailable

        with self.assertRaises(ModelUnavailable) as ctx:
            ae.expression_edit(self.img, None, face_box=self.box)
        self.assertIn("expression=", str(ctx.exception))

    def test_no_face_box_and_no_detector_is_a_named_refusal(self):
        from nomorals.media.directed import ai_edit as ae
        from nomorals.media.errors import ModelUnavailable

        with self.assertRaises(ModelUnavailable) as ctx:
            ae.expression_edit(self.img, None, expression="smile")
        self.assertIn("face_box", str(ctx.exception))

    def test_source_image_without_mediapipe_names_the_alternative(self):
        from nomorals.media.directed import ai_edit as ae
        from nomorals.media.errors import ModelUnavailable

        with self.assertRaises(ModelUnavailable) as ctx:
            ae.expression_edit(self.img, _synthetic_face(),
                               face_box=self.box)
        self.assertIn("expression=", str(ctx.exception))

    def test_directed_tool_expression_op(self):
        from nomorals.tools import directed as directed_mod

        context = SimpleNamespace(settings=SimpleNamespace())
        reg = _registry(context)
        directed_mod.register(reg)
        edit = reg.fns["edit_image"]
        path = os.path.join(tempfile.mkdtemp(prefix="s46-expr-"),
                            "face.png")
        _synthetic_face(path)
        out = edit(path, "expression", expression="smile",
                   face_box="0.2,0.1,0.8,0.95")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["backend"], "param-expression(smile)")
        self.assertTrue(Path(out["path"]).exists())
        bad = edit(path, "expression")
        self.assertFalse(bad["ok"])
        self.assertIn("expression=", bad["error"])
        bad_box = edit(path, "expression", expression="smile",
                       face_box="1,2,3")
        self.assertFalse(bad_box["ok"])
        self.assertIn("face_box", bad_box["error"])


# ── 3. imggen torch gates: census + deferred path ─────────────────────


class ImgGenGateCensusTests(unittest.TestCase):
    def test_torch_gated_modules_raise_imggen_error_not_importerror(self):
        for mod in ("unet", "lora", "train", "sdcompat", "sdxl", "flux"):
            with self.subTest(mod=mod):
                with self.assertRaises(ImgGenError) as ctx:
                    __import__(f"nomorals.media.imggen.{mod}")
                self.assertIn("torch", str(ctx.exception).lower())

    def test_image_folder_dataset_is_an_honest_error_not_a_nonetype(self):
        from nomorals.media.imggen.data import ImageFolderDataset

        with self.assertRaises(ImgGenError) as ctx:
            ImageFolderDataset([])
        self.assertIn("torch", str(ctx.exception).lower())

    def test_manifest_helpers_still_work_without_torch(self):
        from nomorals.media.imggen.data import (
            build_dataset_manifest,
            load_manifest,
        )

        folder = tempfile.mkdtemp(prefix="s46-man-")
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ("a.png", "b.png"):
            Image.new("RGB", (8, 8)).save(os.path.join(folder, name))
        out_path = os.path.join(folder, "m.jsonl")
        summary = build_dataset_manifest(folder, out_path)
        self.assertEqual(summary["images"], 2)
        rows = load_manifest(out_path)
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["image"] for r in rows},
                         {os.path.join(folder, "a.png"),
                          os.path.join(folder, "b.png")})


class DeferredJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        from nomorals.media.imggen.studio import Studio

        self.tmp = tempfile.mkdtemp(prefix="s46-defer-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = Studio()
        self.studio.deferred_dir = os.path.join(self.tmp, "deferred")

    def test_defer_records_a_pending_job_on_disk(self):
        job = self.studio.defer_generate("a red balloon",
                                         steps=10, seed=1)
        self.assertEqual(job["status"], "pending")
        self.assertEqual(job["kwargs"], {"steps": 10, "seed": 1})
        self.assertTrue(
            Path(self.studio.deferred_dir, job["id"] + ".json").exists())
        self.assertEqual(
            [j["id"] for j in self.studio.deferred_jobs()], [job["id"]])

    def test_defer_refuses_empty_prompt_and_unknown_kwargs(self):
        with self.assertRaises(ImgGenError):
            self.studio.defer_generate("   ")
        with self.assertRaises(ImgGenError) as ctx:
            self.studio.defer_generate("x", bogus=1)
        self.assertIn("bogus", str(ctx.exception))

    def test_run_on_a_torchless_box_stays_pending_with_the_reason(self):
        job = self.studio.defer_generate("a red balloon")
        outcomes = self.studio.run_deferred(job["id"])
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["status"], "pending")
        self.assertEqual(outcomes[0]["attempts"], 1)
        self.assertIn("torch", outcomes[0]["last_error"].lower())
        self.assertEqual(
            self.studio.deferred_jobs(status="pending")[0]["id"],
            job["id"])

    def test_run_marks_done_when_generate_succeeds(self):
        job = self.studio.defer_generate("a red balloon", seed=7)
        with mock.patch.object(
                type(self.studio), "generate",
                return_value=["/tmp/s46-render.png"]) as gen:
            outcomes = self.studio.run_deferred(job["id"])
        self.assertEqual(outcomes[0]["status"], "done")
        self.assertEqual(outcomes[0]["paths"], ["/tmp/s46-render.png"])
        gen.assert_called_once()
        self.assertEqual(gen.call_args.args[0], "a red balloon")

    def test_cancel_pending_and_refuse_cancel_done(self):
        job = self.studio.defer_generate("a red balloon")
        out = self.studio.cancel_deferred(job["id"])
        self.assertTrue(out["cancelled"])
        self.assertEqual(self.studio.deferred_jobs(), [])
        with self.assertRaises(ImgGenError):
            self.studio.cancel_deferred(job["id"])
        job2 = self.studio.defer_generate("a blue kite")
        with mock.patch.object(type(self.studio), "generate",
                               return_value=["/tmp/s46-render.png"]):
            self.studio.run_deferred(job2["id"])
        with self.assertRaises(ImgGenError) as ctx:
            self.studio.cancel_deferred(job2["id"])
        self.assertIn("already rendered", str(ctx.exception))

    def test_run_unknown_job_is_a_named_refusal(self):
        with self.assertRaises(ImgGenError):
            self.studio.run_deferred("no-such-job")

    def test_imggen_cli_defer_and_deferred_parse(self):
        from nomorals.cmdline.parser import _parser

        args = _parser().parse_args(
            ["imggen", "defer", "a red balloon", "--seed", "3"])
        self.assertEqual(args.imggen_action, "defer")
        self.assertEqual(args.seed, 3)
        args = _parser().parse_args(["imggen", "deferred", "run", "abc"])
        self.assertEqual(args.imggen_action, "deferred")
        self.assertEqual(args.deferred_action, "run")
        self.assertEqual(args.job, "abc")

    def test_imggen_cli_defer_list_run_cancel(self):
        from nomorals.cmdline.commands.imggen import (
            _cmd_imggen_defer,
            _cmd_imggen_deferred,
        )
        from nomorals.cmdline.parser import _parser

        env = {"DEVON_IMGGEN_DIR": os.path.join(self.tmp, "imggen")}
        with mock.patch.dict(os.environ, env):
            args = _parser().parse_args(
                ["imggen", "defer", "a red balloon", "--seed", "3"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = _cmd_imggen_defer(args, SimpleNamespace())
            self.assertEqual(code, 0, buf.getvalue())
            job_id = buf.getvalue().split("deferred ")[1].split(":")[0]
            args = _parser().parse_args(["imggen", "deferred", "list"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = _cmd_imggen_deferred(args, SimpleNamespace())
            self.assertEqual(code, 0)
            self.assertIn(job_id, buf.getvalue())
            self.assertIn("a red balloon", buf.getvalue())
            args = _parser().parse_args(
                ["imggen", "deferred", "run", job_id])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = _cmd_imggen_deferred(args, SimpleNamespace())
            self.assertEqual(code, 0)
            self.assertIn("still pending", buf.getvalue())
            args = _parser().parse_args(
                ["imggen", "deferred", "cancel", job_id])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = _cmd_imggen_deferred(args, SimpleNamespace())
            self.assertEqual(code, 0)
            self.assertIn("cancelled", buf.getvalue())


# ── 4. SDXL controlnets == {} ─────────────────────────────────────────


@contextlib.contextmanager
def _stub_torch():
    """A torch stub just real enough to import the imggen model
    modules (their classes subclass nn.Module and decorate with
    @torch.no_grad()). Restores sys.modules + TORCH_AVAILABLE on
    exit so the rest of the suite still sees the real gate."""
    import contextlib as _cl

    torch_mod = types.ModuleType("torch")
    nn_mod = types.ModuleType("torch.nn")
    f_mod = types.ModuleType("torch.nn.functional")
    cuda_mod = types.ModuleType("torch.cuda")

    class _Module:
        def __init__(self, *args, **kwargs):
            pass

        def __call__(self, *args, **kwargs):
            return None

    class _NoGradCtx(_cl.ContextDecorator):
        def __enter__(self):
            return None

        def __exit__(self, *exc):
            return False

    def _no_grad(fn=None):
        if fn is None:
            return _NoGradCtx()
        if callable(fn):
            return _NoGradCtx()(fn)
        return _NoGradCtx()

    nn_mod.Module = _Module
    nn_mod.functional = f_mod
    torch_mod.nn = nn_mod
    torch_mod.nn.functional = f_mod
    torch_mod.no_grad = _no_grad
    torch_mod.inference_mode = _no_grad
    torch_mod.Tensor = type("Tensor", (), {})
    torch_mod.device = lambda *a, **k: "cpu"
    cuda_mod.is_available = lambda: False
    torch_mod.cuda = cuda_mod
    for name in ("float32", "float16", "bfloat16", "float64",
                 "int64", "int32", "long", "uint8"):
        setattr(torch_mod, name, name)
    import nomorals.media.imggen as ig
    import nomorals.media.imggen.pipeline as _pl

    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.dict(sys.modules, {
        "torch": torch_mod, "torch.nn": nn_mod,
        "torch.nn.functional": f_mod, "torch.cuda": cuda_mod,
    }))
    # TORCH_AVAILABLE is bound into each module at its import, so
    # patch the package AND the already-imported pipeline module.
    stack.enter_context(mock.patch.object(ig, "TORCH_AVAILABLE", True))
    stack.enter_context(mock.patch.object(_pl, "TORCH_AVAILABLE", True))
    # pipeline.py only binds the `torch` name when TORCH_AVAILABLE
    # is true at ITS import; this process imported it under False,
    # so bind the stub explicitly.
    stack.enter_context(
        mock.patch.object(_pl, "torch", torch_mod, create=True))
    try:
        for key in ("nomorals.media.imggen.sdxl",
                    "nomorals.media.imggen.sdcompat",
                    "nomorals.media.imggen.flux"):
            sys.modules.pop(key, None)
        yield
    finally:
        stack.close()


class ControlnetSemanticsTests(unittest.TestCase):
    def test_native_pipeline_empty_means_supported_none_attached(self):
        from nomorals.media.imggen.pipeline import NativePipeline

        with _stub_torch():
            unet = SimpleNamespace(
                eval=lambda: unet, to=lambda d: None,
                parameters=lambda: [])
            enc = SimpleNamespace(
                eval=lambda: enc, to=lambda d: None,
                parameters=lambda: [])
            pipe = NativePipeline(unet, enc)
            self.assertTrue(pipe.controlnets_supported)
            self.assertEqual(pipe.controlnets, {})
            pipe.attach_controlnet("canny", lambda *a: None)
            self.assertIn("canny", pipe.controlnets)

    def test_from_components_maps_none_to_supported_empty(self):
        from nomorals.media.imggen.pipeline import NativePipeline

        with _stub_torch():
            def _fake():
                obj = SimpleNamespace()
                obj.eval = lambda: obj
                obj.to = lambda d: None
                obj.parameters = lambda: []
                return obj

            pipe = NativePipeline.from_components({
                "unet": _fake(), "text_encoder": _fake(),
                "controlnets": None})
            self.assertTrue(pipe.controlnets_supported)
            self.assertEqual(pipe.controlnets, {})
            pipe2 = NativePipeline.from_components({
                "unet": _fake(), "text_encoder": _fake(),
                "controlnets": {"canny": lambda *a: None}})
            self.assertIn("canny", pipe2.controlnets)

    def _adapters(self):
        import importlib

        with _stub_torch():
            sdxl = importlib.import_module("nomorals.media.imggen.sdxl")
            sd = importlib.import_module("nomorals.media.imggen.sdcompat")
            fx = importlib.import_module("nomorals.media.imggen.flux")
            fake = SimpleNamespace(warnings=[], device="cpu")
            return {
                "sdxl": sdxl.SDXLStudioAdapter(fake),
                "sd15": sd.SD15StudioAdapter(fake),
                "flux": fx.FLUXStudioAdapter(fake),
            }

    def test_all_adapters_answer_none_and_not_supported(self):
        for name, adapter in self._adapters().items():
            with self.subTest(adapter=name):
                self.assertIsNone(adapter.controlnets, name)
                self.assertFalse(adapter.controlnets_supported, name)

    def test_adapters_refuse_attach_by_name(self):
        for name, adapter in self._adapters().items():
            with self.subTest(adapter=name):
                with self.assertRaises(ImgGenError) as ctx:
                    adapter.attach_controlnet("canny", lambda *a: None)
                self.assertIn("ControlNet", str(ctx.exception))

    def test_adapters_refuse_conditioning_but_accept_none(self):
        from PIL import Image as _Image

        from nomorals.media.imggen.pipeline import PipelineConfig

        for name, adapter in self._adapters().items():
            with self.subTest(adapter=name):
                with self.assertRaises(ImgGenError) as ctx:
                    adapter.generate("a cat", PipelineConfig(),
                                     conditioning=[object()])
                self.assertIn("ControlNet", str(ctx.exception))
                # None / [] both mean "no control requested" and
                # reach the (fake) pipeline instead of refusing.
                fake_pipe = SimpleNamespace(
                    warnings=[], device="cpu",
                    generate=lambda *a, **k: [_Image.new("RGB", (8, 8))])
                adapter._pipe = fake_pipe
                out = adapter.generate("a cat", PipelineConfig(),
                                       conditioning=None)
                self.assertEqual(len(out), 1)
                out = adapter.generate("a cat", PipelineConfig(),
                                       conditioning=[])
                self.assertEqual(len(out), 1)


if __name__ == "__main__":
    unittest.main()
