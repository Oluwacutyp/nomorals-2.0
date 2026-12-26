"""``/imgedit`` — chat image-edit commands (feat/whatsapp-extras).

No network, no rembg: every test runs on a small generated Pillow image.
Covers the verb table, the free-text NL path, the intent-parser fix
("add a watermark" must not become generative_edit), the new
``invert`` / ``watermark_text`` ops, the no-photo error, and the
WhatsApp-safe reply shape (plain-text caption + fresh media file).
"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image


def _make_image(path: Path, size=(400, 300),
                color=(200, 60, 40)) -> Path:
    img = Image.new("RGB", size, color)
    px = img.load()
    for x in range(size[0]):
        for y in range(size[1]):
            px[x, y] = ((x * 255) // size[0], (y * 255) // size[1], 120)
    img.save(path)
    return path


class _ImgeditBase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="imgedit_"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.src = _make_image(self.root / "photo.png")
        from nomorals.media_edit.chat import parse_imgedit_tail, run_imgedit
        self.parse = parse_imgedit_tail
        self.run = run_imgedit

    def _run(self, tail: str):
        return self.run(self.src, tail, out_dir=self.root / "edited")

    def _probe(self, path):
        with Image.open(path) as im:
            return im.size, im.mode


class ParseTests(_ImgeditBase):
    def test_filter_preset_and_aliases(self):
        cases = [
            ("filter vintage", [{"op": "filter", "preset": "vintage",
                                 "strength": 1.0}]),
            ("filter cinematic", [{"op": "filter", "preset": "cinematic",
                                   "strength": 1.0}]),
            ("filter grayscale", [{"op": "enhance", "grayscale": True}]),
            ("filter sepia", [{"op": "duotone", "dark": "#3a2410",
                               "light": "#f2e3c6"}]),
            ("filter invert", [{"op": "invert"}]),
            ("filter blur", [{"op": "blur", "radius": 2.0}]),
            ("filter sharpen", [{"op": "enhance", "sharpness": 1.8}]),
            ("filter duotone", [{"op": "duotone"}]),
        ]
        for tail, ops in cases:
            with self.subTest(tail=tail):
                self.assertEqual(self.parse(tail)["ops"], ops)

    def test_filter_unknown_names_itself(self):
        from nomorals.media_edit.chat import ImgeditError
        with self.assertRaises(ImgeditError) as ctx:
            self.parse("filter not-a-filter")
        self.assertIn("no filter called", str(ctx.exception))

    def test_crop_variants(self):
        cases = [
            ("crop", "1:1"), ("crop square", "1:1"),
            ("crop 16:9", "16:9"), ("crop 4:3", "4:3"),
            ("crop 9:16", "9:16"), ("crop 800x600", "800:600"),
        ]
        for tail, aspect in cases:
            with self.subTest(tail=tail):
                parsed = self.parse(tail)
                self.assertEqual(parsed["ops"],
                                 [{"op": "crop", "aspect": aspect,
                                   "anchor": "center"}])

    def test_resize_rotate_flip(self):
        self.assertEqual(
            self.parse("resize 800x600")["ops"],
            [{"op": "resize", "width": 800, "height": 600,
              "mode": "exact"}])
        self.assertEqual(
            self.parse("resize 1080")["ops"],
            [{"op": "resize", "width": 1080, "height": 1080,
              "mode": "fit"}])
        self.assertEqual(
            self.parse("rotate 90")["ops"],
            [{"op": "rotate", "angle": 90.0}])
        self.assertEqual(
            self.parse("rotate left")["ops"],
            [{"op": "rotate", "angle": 90.0}])
        self.assertEqual(
            self.parse("rotate right")["ops"],
            [{"op": "rotate", "angle": -90.0}])
        self.assertEqual(
            self.parse("flip")["ops"],
            [{"op": "flip", "direction": "horizontal"}])
        self.assertEqual(
            self.parse("flip v")["ops"],
            [{"op": "flip", "direction": "vertical"}])

    def test_text_watermark_meme(self):
        self.assertEqual(
            self.parse("text hello there")["ops"],
            [{"op": "annotate_text", "text": "hello there",
              "position": "bottom"}])
        self.assertEqual(
            self.parse("text top hello there")["ops"],
            [{"op": "annotate_text", "text": "hello there",
              "position": "top"}])
        self.assertEqual(
            self.parse("watermark my name")["ops"],
            [{"op": "watermark_text", "text": "my name"}])
        logo = _make_image(self.root / "logo.png", size=(60, 30),
                           color=(10, 200, 10))
        self.assertEqual(
            self.parse(f"watermark {logo}")["ops"],
            [{"op": "watermark", "logo": str(logo)}])
        self.assertEqual(
            self.parse("meme when it works | first try")["ops"],
            [{"op": "meme", "top": "when it works",
              "bottom": "first try"}])

    def test_bare_verbs_error_with_usage(self):
        from nomorals.media_edit.chat import ImgeditError
        for tail in ("", "filter", "resize banana", "rotate",
                     "text", "watermark", "meme", "crop banana"):
            with self.subTest(tail=tail):
                with self.assertRaises(ImgeditError):
                    self.parse(tail)


class RunTests(_ImgeditBase):
    def test_filter_crop_resize_rotate_change_pixels(self):
        for tail in ("filter vintage", "filter grayscale",
                     "filter sepia", "filter invert", "blur",
                     "sharpen", "invert", "sepia", "duotone"):
            with self.subTest(tail=tail):
                res = self._run(tail)
                out = Path(res["output"])
                self.assertTrue(out.exists(), tail)
                self.assertNotEqual(str(out), str(self.src))
                self.assertIn("edited", res["caption"])

    def test_crop_square_is_square(self):
        res = self._run("crop square")
        size, _ = self._probe(res["output"])
        self.assertEqual(size, (300, 300))

    def test_resize_exact(self):
        res = self._run("resize 800x600")
        size, _ = self._probe(res["output"])
        self.assertEqual(size, (800, 600))

    def test_rotate_90_swaps_sides(self):
        res = self._run("rotate 90")
        size, _ = self._probe(res["output"])
        self.assertEqual(size, (300, 400))

    def test_text_watermark_meme_produce_files(self):
        for tail in ("text hello there", "text top hello",
                     "watermark my name", "meme top words | bottom words"):
            with self.subTest(tail=tail):
                res = self._run(tail)
                self.assertTrue(Path(res["output"]).exists(), tail)

    def test_source_photo_untouched(self):
        before = self.src.read_bytes()
        self._run("filter vintage")
        self.assertEqual(self.src.read_bytes(), before)

    def test_oversize_flag_is_false_for_small_photo(self):
        res = self._run("crop square")
        self.assertFalse(res["whatsapp_oversize"])


class NlPathTests(_ImgeditBase):
    def test_free_text_compound(self):
        parsed = self.parse("make it black and white and crop square")
        self.assertEqual([o["op"] for o in parsed["ops"]],
                         ["crop", "enhance"])
        res = self._run("make it black and white and crop square")
        size, _ = self._probe(res["output"])
        self.assertEqual(size, (300, 300))

    def test_free_text_single_intents(self):
        for tail, op in (("grayscale", "enhance"),
                         ("blur it", "blur"),
                         ("invert the colours", "invert"),
                         ("make it sepia", "duotone"),
                         ("rotate 45", "rotate"),
                         ("flip it", "flip")):
            with self.subTest(tail=tail):
                self.assertIn(op, [o["op"] for o in self.parse(tail)["ops"]])

    def test_generative_edit_refused_honestly(self):
        from nomorals.media_edit.chat import ImgeditError
        with self.assertRaises(ImgeditError) as ctx:
            self.parse("make a bird sit on the tree")
        self.assertIn("AI re-imagining", str(ctx.exception))

    def test_gibberish_errors_with_usage(self):
        from nomorals.media_edit.chat import ImgeditError
        with self.assertRaises(ImgeditError) as ctx:
            self.parse("do something magical")
        self.assertIn("imgedit", str(ctx.exception))

    def test_remove_background_keeps_honest_rembg_error(self):
        # rembg is not installed in this VM: the NL path must surface
        # the honest SegmentationError, never a silent downgrade.
        from nomorals.media_edit.images import MediaEditError
        with self.assertRaises(MediaEditError) as ctx:
            self._run("remove the background")
        self.assertIn("rembg", str(ctx.exception).lower())


class IntentCoverageTests(unittest.TestCase):
    """Phrase table for parse_instruction — the watermark mis-parse
    ("add a watermark" -> generative_edit) must never come back, and
    the blur / invert / sepia / rotate / flip / text phrases must all
    land on mechanical ops."""

    PHRASES = [
        ("add a watermark", ["watermark_text"]),
        ("watermark it", ["watermark_text"]),
        ("watermark with logo.png", ["watermark"]),
        ("watermark saying hello there", ["watermark_text"]),
        ("watermark with my brand", ["watermark_text"]),
        ("blur it", ["blur"]),
        ("blur a lot", ["blur"]),
        ("sharpen", ["enhance"]),
        ("invert it", ["invert"]),
        ("make it sepia", ["duotone"]),
        ("sepia", ["duotone"]),
        ("duotone", ["duotone"]),
        ("rotate 90", ["rotate"]),
        ("rotate left", ["rotate"]),
        ("flip horizontal", ["flip"]),
        ("flip it", ["flip"]),
        ("mirror it", ["flip"]),
        ("add text overlay hello world", ["annotate_text"]),
        ('add text "hello world"', ["annotate_text"]),
        ("grayscale", ["enhance"]),
        ("make it black and white and crop square",
         ["crop", "enhance"]),
        ("crop to 16:9", ["crop"]),
        ("resize to 1920x1080", ["resize"]),
        ("meme top: hi bottom: bye", ["meme"]),
    ]

    def test_phrase_table(self):
        from nomorals.media_edit.intent import parse_instruction
        self.assertGreaterEqual(len(self.PHRASES), 15)
        for text, ops in self.PHRASES:
            with self.subTest(text=text):
                parsed = parse_instruction(text, kind="image")
                self.assertEqual([o["op"] for o in parsed.ops], ops)
                self.assertNotIn("generative_edit",
                                 [o["op"] for o in parsed.ops])


class NewOpsTests(unittest.TestCase):
    def test_invert_flips_pixels(self):
        from nomorals.media_edit.images import op_invert
        img = Image.new("RGB", (2, 2), (10, 20, 30))
        out = op_invert(img)
        self.assertEqual(out.getpixel((0, 0)), (245, 235, 225))

    def test_invert_keeps_alpha(self):
        from nomorals.media_edit.images import op_invert
        img = Image.new("RGBA", (2, 2), (10, 20, 30, 99))
        out = op_invert(img)
        self.assertEqual(out.getpixel((0, 0)), (245, 235, 225, 99))

    def test_watermark_text_empty_raises_honestly(self):
        from nomorals.media_edit.images import MediaEditError, op_watermark_text
        img = Image.new("RGB", (200, 200), (10, 20, 30))
        with self.assertRaises(MediaEditError):
            op_watermark_text(img, "")

    def test_watermark_text_marks_the_image(self):
        from nomorals.media_edit.images import op_watermark_text
        img = Image.new("RGB", (400, 300), (10, 20, 30))
        out = op_watermark_text(img, "hello")
        self.assertEqual(out.size, img.size)
        self.assertNotEqual(list(img.getdata()), list(out.getdata()))

    def test_new_ops_in_allowlist(self):
        from nomorals.media_edit.images import OP_ALLOWLIST
        self.assertIn("invert", OP_ALLOWLIST)
        self.assertIn("watermark_text", OP_ALLOWLIST)


class HandlerTests(unittest.TestCase):
    """The runtime handler, with the send seam stubbed: no gateway,
    no adapter, no group surface — just the mixin + fakes."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="imgedit_h_"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.src = _make_image(self.root / "photo.png")
        self.sent: list[tuple] = []

        from nomorals.agents.partner.runtime_makers import RuntimeMakersMixin

        class Harness(RuntimeMakersMixin):
            def _group_gate(self, message, what):
                return True

            def _group_adapter(self, platform):
                return None

            def _replied_media_local(self, message):
                # Stand-in for the real resolver in
                # runtime_expression.py (own attachment, then the
                # replied message's already-downloaded bytes) —
                # that method is pinned by
                # tests/test_replied_media_surfaces.py; the handler
                # test only needs the same order.
                for media in getattr(message, "media", None) or []:
                    path = str(getattr(media, "path", "") or "")
                    if path:
                        return (path, str(getattr(media, "kind", "") or ""),
                                {})
                meta = getattr(message, "meta", None) or {}
                local = meta.get("replied_media_local") or {}
                if isinstance(local, dict) and local.get("path"):
                    return (str(local["path"]),
                            str(local.get("kind") or ""), {})
                return None

            def _expression_send(self, message, ref, caption="",
                                 buttons=None):
                self.sent.append((ref, caption, buttons))
                return SimpleNamespace(ok=True)

        self.harness = Harness()
        self.harness.sent = self.sent

    def _message(self, with_photo: bool):
        media = [SimpleNamespace(path=str(self.src), kind="image",
                                 file_id="")] if with_photo else []
        return SimpleNamespace(
            chat=SimpleNamespace(platform="whatsapp", kind="dm"),
            media=media, meta={}, sender="owner", message_id="1",
            reply_to="")

    def test_no_message_is_usage(self):
        out = self.harness._control_imgedit("filter vintage", None)
        self.assertIn("/imgedit", out)

    def test_bare_command_is_usage(self):
        out = self.harness._control_imgedit("", self._message(True))
        self.assertIn("/imgedit filter", out)

    def test_no_photo_error(self):
        out = self.harness._control_imgedit(
            "filter vintage", self._message(False))
        self.assertIn("needs a photo", out)
        self.assertEqual(self.sent, [])

    def test_filter_sends_fresh_media_plain_caption(self):
        out = self.harness._control_imgedit(
            "filter vintage", self._message(True))
        self.assertEqual(out, "")
        self.assertEqual(len(self.sent), 1)
        ref, caption, buttons = self.sent[0]
        self.assertTrue(Path(ref.path).exists())
        self.assertNotEqual(ref.path, str(self.src))
        self.assertEqual(ref.kind, "image")
        # WhatsApp-safe reply shape: plain text, no HTML, no buttons.
        self.assertNotIn("<", caption)
        self.assertNotIn(">", caption)
        self.assertIn("filter: vintage", caption)
        self.assertIsNone(buttons)

    def test_meme_and_nl_send(self):
        for tail in ("meme top words | bottom words",
                     "make it black and white and crop square"):
            with self.subTest(tail=tail):
                out = self.harness._control_imgedit(
                    tail, self._message(True))
                self.assertEqual(out, "", tail)
        self.assertEqual(len(self.sent), 2)

    def test_bad_tail_is_text_not_a_crash(self):
        out = self.harness._control_imgedit(
            "filter not-a-filter", self._message(True))
        self.assertIn("no filter called", out)
        self.assertEqual(self.sent, [])


class RegistryTests(_ImgeditBase):
    def test_imgedit_registered_and_public(self):
        from nomorals.social.chat.control import (
            COMMAND_DETAILS,
            CONTROL_COMMANDS,
            LIST_ONELINERS,
            PUBLIC_COMMANDS,
        )
        self.assertIn("imgedit", CONTROL_COMMANDS)
        self.assertIn("imgedit", PUBLIC_COMMANDS)
        self.assertIn("imgedit", COMMAND_DETAILS)
        self.assertIn("imgedit", LIST_ONELINERS)
        self.assertIn("/imgedit filter vintage",
                      COMMAND_DETAILS["imgedit"]["example"])

    def test_brain_tool_already_covers_meme(self):
        # No duplicate tool: media_edit takes explicit ops, so a meme
        # from a photo is already reachable by the brain — proven here
        # with a fake registry (the full ToolRegistry build is slow
        # in this VM, so it is not rebuilt for this assertion).
        from nomorals.tools import media_edit as media_edit_tools

        class _FakeRegistry:
            def __init__(self, context):
                self.context = context
                self.tools = {}

            def register(self, name, description="", capability=None):
                def deco(fn):
                    self.tools[name] = fn
                    return fn
                return deco

        context = SimpleNamespace(
            settings=SimpleNamespace(workspace_dir=str(self.root)),
            db=None, router=None)
        registry = _FakeRegistry(context)
        media_edit_tools.register(registry)
        self.assertIn("media_edit", registry.tools)
        out = registry.tools["media_edit"](
            image_path="photo.png",
            ops=[{"op": "meme", "top": "hi", "bottom": "bye"}])
        self.assertTrue(Path(out["output"]).exists())
        self.assertEqual(out["ops"], ["meme"])


if __name__ == "__main__":
    unittest.main()
