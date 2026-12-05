"""Keying + LUT/OCIO families — EffectCraft remainder lane 1.

Ports the keying family (keying.rs, keylight.rs, keying2.rs) and the
LUT/OCIO family (ocio/{registry,effects,lut,space,cdl}.rs, utility.rs)
from EffectCraft into nomorals/media/effects/, as real implementations.
Every expectation below is derived from the Rust math, not from the
implementation under test; the tests were written first and run on base
9c5b7f0f, where every new name raises EffectError (unknown effect).
Keying effects return RGBA (the matte is the point); LUT/OCIO effects
return RGB. `_arr` is raw `np.asarray`, so a keying pixel is a 4-tuple
and a LUT pixel is a 3-tuple.
"""
from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from nomorals.media.effects import effects as fx


def _arr(img: Image.Image) -> np.ndarray:
    return np.asarray(img)


def _alpha(img: Image.Image) -> np.ndarray:
    if img.mode == "RGBA":
        return np.asarray(img.split()[3]).astype(np.float64)
    return np.full(img.size[::-1], 255.0)


def _green_screen(w: int = 32, h: int = 24) -> Image.Image:
    """Green background, red subject block in the middle, one blue pixel."""
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :] = (0, 200, 0)
    arr[8:16, 12:20] = (200, 30, 30)
    arr[0, 0] = (30, 30, 200)
    return Image.fromarray(arr, mode="RGB")


def _grey_ramp(w: int = 16, h: int = 4) -> Image.Image:
    vals = np.linspace(0, 255, w).astype(np.uint8)
    arr = np.repeat(vals[None, :, None], h, axis=0)
    arr = np.repeat(arr, 3, axis=2)
    return Image.fromarray(arr, mode="RGB")


CUBE_SWAP_RB = """# swap R and B channels, 2x2x2 (red fastest rows)
LUT_3D_SIZE 2
DOMAIN_MIN 0.0 0.0 0.0
DOMAIN_MAX 1.0 1.0 1.0
0.0 0.0 0.0
0.0 0.0 1.0
0.0 1.0 0.0
0.0 1.0 1.0
1.0 0.0 0.0
1.0 0.0 1.0
1.0 1.0 0.0
1.0 1.0 1.0
"""

CUBE_IDENTITY_2 = """LUT_3D_SIZE 2
0.0 0.0 0.0
1.0 0.0 0.0
0.0 1.0 0.0
1.0 1.0 0.0
0.0 0.0 1.0
1.0 0.0 1.0
0.0 1.0 1.0
1.0 1.0 1.0
"""


class LinearColorKeyTest(unittest.TestCase):
    def test_green_keyed_out_red_kept(self) -> None:
        out = fx.apply_effect("linear_color_key", _green_screen(),
                              {"key_color": [0, 200, 0]})
        a = _alpha(out)
        self.assertEqual(a[2, 2], 0)          # pure key colour -> transparent
        self.assertEqual(a[12, 16], 255)      # red subject -> opaque
        self.assertEqual(a[0, 0], 255)        # blue pixel -> opaque

    def test_keep_operation_inverts(self) -> None:
        out = fx.apply_effect("linear_color_key", _green_screen(),
                              {"key_color": [0, 200, 0],
                               "key_operation": 1})
        a = _alpha(out)
        self.assertEqual(a[2, 2], 255)
        self.assertEqual(a[12, 16], 0)

    def test_hue_match_mode(self) -> None:
        out = fx.apply_effect("linear_color_key", _green_screen(),
                              {"key_color": [0, 200, 0],
                               "match_colors": 1})
        a = _alpha(out)
        self.assertEqual(a[2, 2], 0)
        self.assertEqual(a[12, 16], 255)

    def test_tolerance_softness_ramp(self) -> None:
        # A pixel 0.32 away from the key (in normalised RGB distance) with
        # tolerance 0.25 / softness 0.10 sits part-way up the ramp.
        img = Image.fromarray(np.array([[[100, 200, 100]]], dtype=np.uint8))
        out = fx.apply_effect("linear_color_key", img,
                              {"key_color": [0, 200, 0],
                               "tolerance": 25.0, "softness": 10.0})
        a = _alpha(out)[0, 0]
        dist = math.sqrt(100 * 100 * 2) / (255.0 * math.sqrt(3.0))
        expect = (dist - 0.25) / 0.10 * 255.0
        self.assertAlmostEqual(a, expect, delta=2.0)


class ColorKeyTest(unittest.TestCase):
    def test_hard_key_with_tolerance(self) -> None:
        out = fx.apply_effect("color_key", _green_screen(),
                              {"key_color": [0, 200, 0],
                               "color_tolerance": 0.0})
        a = _alpha(out)
        self.assertEqual(a[2, 2], 0)
        self.assertEqual(a[12, 16], 255)

    def test_tolerance_keeps_near_key(self) -> None:
        img = Image.fromarray(np.array([[[10, 190, 10]]], dtype=np.uint8))
        out = fx.apply_effect("color_key", img,
                              {"key_color": [0, 200, 0],
                               "color_tolerance": 20.0})
        self.assertEqual(_alpha(out)[0, 0], 0)


class LumaKeyTest(unittest.TestCase):
    def test_key_out_darker_default(self) -> None:
        out = fx.apply_effect("luma_key", _grey_ramp(),
                              {"threshold": 128.0})
        a = _alpha(out)
        self.assertEqual(a[0, 0], 0)      # black keyed out
        self.assertEqual(a[0, 15], 255)   # white kept

    def test_key_out_brighter(self) -> None:
        out = fx.apply_effect("luma_key", _grey_ramp(),
                              {"key_type": 0, "threshold": 128.0})
        a = _alpha(out)
        self.assertEqual(a[0, 0], 255)
        self.assertEqual(a[0, 15], 0)

    def test_key_out_similar_band(self) -> None:
        out = fx.apply_effect("luma_key", _grey_ramp(),
                              {"key_type": 2, "threshold": 128.0,
                               "tolerance": 20.0})
        a = _alpha(out)
        mid = int(round(128 / 255 * 15))
        self.assertEqual(a[0, mid], 0)    # inside the band -> keyed out
        self.assertEqual(a[0, 0], 255)    # outside the band -> kept


class ColorDifferenceKeyTest(unittest.TestCase):
    def test_blue_key_splits_partials(self) -> None:
        out = fx.apply_effect("color_difference_key", _green_screen(),
                              {"key_color": [0, 200, 0]})
        a = _alpha(out)
        # Green pixel: both partial mattes are 1, so the combined matte is 0.
        self.assertEqual(a[2, 2], 0)
        self.assertEqual(a[12, 16], 255)

    def test_matte_view_returns_grey(self) -> None:
        out = fx.apply_effect("color_difference_key", _green_screen(),
                              {"key_color": [0, 200, 0], "view": 6})
        arr = _arr(out)
        self.assertEqual(arr.shape[2], 4)
        # Corrected matte view: green background transparent (grey 0),
        # red subject opaque (grey 255).
        self.assertEqual(arr[2, 2, 0], 0)
        self.assertEqual(arr[12, 16, 0], 255)

    def test_source_view_passes_through(self) -> None:
        out = fx.apply_effect("color_difference_key", _green_screen(),
                              {"key_color": [0, 200, 0], "view": 0})
        self.assertTrue(np.array_equal(_arr(out), _arr(_green_screen())))


class ColorRangeKeyTest(unittest.TestCase):
    def test_rgb_space_box(self) -> None:
        out = fx.apply_effect(
            "color_range_key", _green_screen(),
            {"color_space": 2, "min_l": 100.0, "max_l": 255.0,
             "min_a": 0.0, "max_a": 50.0, "min_b": 0.0, "max_b": 50.0})
        a = _alpha(out)
        self.assertEqual(a[12, 16], 0)    # red inside the box -> keyed out
        self.assertEqual(a[2, 2], 255)    # green outside -> kept

    def test_fuzziness_softens_edge(self) -> None:
        # 90 is 10 outside the box on R (0..255 units); fuzz 40 -> 10/40.
        img = Image.fromarray(np.array([[[90, 30, 30]]], dtype=np.uint8))
        out = fx.apply_effect(
            "color_range_key", img,
            {"color_space": 2, "min_l": 100.0, "max_l": 255.0,
             "min_a": 0.0, "max_a": 50.0, "min_b": 0.0, "max_b": 50.0,
             "fuzziness": 40.0})
        self.assertAlmostEqual(_alpha(out)[0, 0], 255 * 10 / 40, delta=2.0)


class ExtractKeyTest(unittest.TestCase):
    def test_luminance_band(self) -> None:
        out = fx.apply_effect("extract_key", _grey_ramp(),
                              {"black_point": 200.0, "white_point": 255.0})
        a = _alpha(out)
        self.assertEqual(a[0, 0], 0)      # dark -> out
        self.assertEqual(a[0, 15], 255)   # bright -> in

    def test_invert_flips(self) -> None:
        out = fx.apply_effect("extract_key", _grey_ramp(),
                              {"black_point": 200.0, "white_point": 255.0,
                               "invert": True})
        a = _alpha(out)
        self.assertEqual(a[0, 0], 255)
        self.assertEqual(a[0, 15], 0)

    def test_red_channel(self) -> None:
        out = fx.apply_effect("extract_key", _green_screen(),
                              {"channel": 1, "black_point": 100.0,
                               "white_point": 255.0})
        a = _alpha(out)
        self.assertEqual(a[12, 16], 255)  # red subject has red=200
        self.assertEqual(a[2, 2], 0)      # green has red=0


class ScreenKeyTest(unittest.TestCase):
    def test_screen_keyed_out(self) -> None:
        out = fx.apply_effect("screen_key", _green_screen(),
                              {"screen_color": [38, 191, 64]})
        a = _alpha(out)
        self.assertEqual(a[2, 2], 0)
        self.assertEqual(a[12, 16], 255)

    def test_matte_view(self) -> None:
        out = fx.apply_effect("screen_key", _green_screen(),
                              {"screen_color": [38, 191, 64], "view": 1})
        arr = _arr(out)
        self.assertEqual(arr[2, 2, 0], 0)
        self.assertEqual(arr[12, 16, 0], 255)


class SpillSuppressorTest(unittest.TestCase):
    def test_faster_limits_primary(self) -> None:
        img = Image.fromarray(np.array([[[30, 200, 30]]], dtype=np.uint8))
        out = fx.apply_effect("spill_suppressor", img,
                              {"color_to_suppress": [0, 255, 0],
                               "suppression": 100.0})
        # Keying returns RGBA: the colour plus the opaque matte.
        self.assertEqual(tuple(_arr(out)[0, 0]), (30, 30, 30, 255))

    def test_better_removes_chroma_projection(self) -> None:
        img = Image.fromarray(np.array([[[30, 200, 30]]], dtype=np.uint8))
        out = fx.apply_effect("spill_suppressor", img,
                              {"color_to_suppress": [0, 255, 0],
                               "color_accuracy": 1,
                               "suppression": 100.0})
        got = _arr(out)[0, 0]
        # Green excess removed along the key chroma direction; the pixel
        # ends up grey-ish, with green no longer dominant.
        self.assertLess(int(got[1]), 200)
        self.assertAlmostEqual(int(got[0]), int(got[2]), delta=1)

    def test_no_spill_untouched(self) -> None:
        img = Image.fromarray(np.array([[[200, 30, 30]]], dtype=np.uint8))
        out = fx.apply_effect("spill_suppressor", img,
                              {"color_to_suppress": [0, 255, 0],
                               "suppression": 100.0})
        self.assertEqual(tuple(_arr(out)[0, 0]), (200, 30, 30, 255))


class AdvancedSpillTest(unittest.TestCase):
    def test_standard_suppresses_dominant_green(self) -> None:
        img = Image.fromarray(np.array([[[30, 200, 30]]], dtype=np.uint8))
        out = fx.apply_effect("advanced_spill_suppressor", img,
                              {"suppression": 100.0})
        # Keying returns RGBA: the colour plus the opaque matte.
        self.assertEqual(tuple(_arr(out)[0, 0]), (30, 30, 30, 255))

    def test_ultra_hue_gated(self) -> None:
        green = Image.fromarray(np.array([[[30, 200, 30]]], dtype=np.uint8))
        red = Image.fromarray(np.array([[[200, 30, 30]]], dtype=np.uint8))
        kw = {"method": 1, "suppression": 100.0,
              "ultra_key_color": [0, 255, 0], "ultra_tolerance": 50.0}
        self.assertLess(int(_arr(fx.apply_effect(
            "advanced_spill_suppressor", green, kw))[0, 0, 1]), 200)
        self.assertEqual(
            tuple(_arr(fx.apply_effect(
                "advanced_spill_suppressor", red, kw))[0, 0]),
            (200, 30, 30, 255))


class KeyCleanerTest(unittest.TestCase):
    def _rgba(self) -> Image.Image:
        arr = np.zeros((8, 8, 4), dtype=np.uint8)
        arr[:, :] = (200, 30, 30, 255)
        arr[3:5, 3:5] = (200, 30, 30, 64)   # semi-transparent core
        return Image.fromarray(arr, mode="RGBA")

    def test_alpha_contrast_pushes_mid_alpha_out(self) -> None:
        out = fx.apply_effect("key_cleaner", self._rgba(),
                              {"alpha_contrast": 200.0})
        a = _alpha(out)
        self.assertLess(a[4, 4], 8)       # 64/255 ~ 0.25 -> below 0.5 -> ~0
        self.assertEqual(a[0, 0], 255)    # opaque stays opaque

    def test_default_leaves_alpha_alone(self) -> None:
        out = fx.apply_effect("key_cleaner", self._rgba(), {})
        a = _alpha(out)
        self.assertEqual(a[4, 4], 64)
        self.assertEqual(a[0, 0], 255)

    def test_transparent_stays_transparent(self) -> None:
        arr = np.zeros((4, 4, 4), dtype=np.uint8)
        arr[:, :] = (200, 30, 30, 0)
        out = fx.apply_effect("key_cleaner",
                              Image.fromarray(arr, mode="RGBA"),
                              {"alpha_contrast": 300.0})
        self.assertTrue((_alpha(out) == 0).all())


class KeylightTest(unittest.TestCase):
    def test_green_screen_keyed_subject_kept(self) -> None:
        out = fx.apply_effect("keylight", _green_screen(),
                              {"screen_color": [0, 200, 0]})
        a = _alpha(out)
        self.assertLess(a[2, 2], 8)       # screen -> (near) transparent
        self.assertGreater(a[12, 16], 247)  # subject -> (near) opaque

    def test_screen_matte_view(self) -> None:
        out = fx.apply_effect("keylight", _green_screen(),
                              {"screen_color": [0, 200, 0], "view": 4})
        arr = _arr(out)
        self.assertLess(int(arr[2, 2, 0]), 8)
        self.assertGreater(int(arr[12, 16, 0]), 247)

    def test_source_view_passes_through(self) -> None:
        out = fx.apply_effect("keylight", _green_screen(),
                              {"screen_color": [0, 200, 0], "view": 0})
        self.assertTrue(np.array_equal(_arr(out), _arr(_green_screen())))

    def test_clip_white_raises_partial_alpha(self) -> None:
        # Clip White rescales the matte: a pixel at raw 0.75 goes fully
        # opaque when the white point drops to 40.
        img = Image.fromarray(np.array([[[40, 90, 40]]], dtype=np.uint8))
        kw = {"screen_color": [0, 200, 0]}
        base = fx.apply_effect("keylight", img, kw)
        clipped = fx.apply_effect(
            "keylight", img,
            dict(kw, screen_matte_clip_white=40.0))
        self.assertLess(int(_alpha(base)[0, 0]), 255)
        self.assertEqual(int(_alpha(clipped)[0, 0]), 255)

    def test_despill_removes_green_cast(self) -> None:
        # A subject pixel with a green cast over black: despill pulls the
        # green primary down toward the balanced secondary.
        img = Image.fromarray(np.array([[[40, 90, 40]]], dtype=np.uint8))
        out = fx.apply_effect("keylight", img,
                              {"screen_color": [0, 200, 0]})
        got = _arr(out)[0, 0]
        self.assertLess(int(got[1]), 90)


class DifferenceMatteTest(unittest.TestCase):
    def test_no_plate_passes_through(self) -> None:
        img = _green_screen()
        out = fx.apply_effect("difference_matte", img, {})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_identical_plate_keys_everything_out(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            plate = Path(d) / "plate.png"
            _green_screen().save(plate)
            out = fx.apply_effect("difference_matte", _green_screen(),
                                  {"plate": str(plate)})
        self.assertTrue((_alpha(out) == 0).all())

    def test_different_plate_keeps_difference(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            plate = Path(d) / "plate.png"
            _green_screen().save(plate)
            img = _green_screen()
            arr = np.array(img)
            arr[12, 16] = (10, 220, 10)   # subject pixel moved
            moved = Image.fromarray(arr)
            out = fx.apply_effect("difference_matte", moved,
                                  {"plate": str(plate)})
        a = _alpha(out)
        self.assertEqual(a[12, 16], 255)
        self.assertEqual(a[2, 2], 0)


class InnerOuterKeyTest(unittest.TestCase):
    def test_box_key(self) -> None:
        out = fx.apply_effect(
            "inner_outer_key", _green_screen(),
            {"foreground": [0.375, 0.333, 0.625, 0.667]})
        a = _alpha(out)
        self.assertEqual(a[12, 16], 255)  # inside the box -> kept
        self.assertEqual(a[2, 2], 0)      # outside -> keyed out

    def test_no_foreground_passes_through(self) -> None:
        out = fx.apply_effect("inner_outer_key", _green_screen(),
                              {"foreground": [0.0, 0.0, 0.0, 0.0]})
        self.assertTrue(np.array_equal(_arr(out), _arr(_green_screen())))

    def test_radius_band_is_partial(self) -> None:
        # A mid-tone column just outside the box edge: the unknown band's
        # colour projection lands halfway between background and foreground.
        arr = np.array(_green_screen())
        arr[:, 11] = (100, 115, 15)
        img = Image.fromarray(arr)
        out = fx.apply_effect(
            "inner_outer_key", img,
            {"foreground": [0.375, 0.333, 0.625, 0.667],
             # Radius 2: the 8x8 box's deepest pixel is 3.5px from an
             # edge, so radius 4 would leave the whole box unknown.
             "single_mask_highlight_radius": 2.0})
        a = _alpha(out)
        self.assertTrue(80 < a[12, 11] < 180)
        self.assertEqual(a[12, 16], 255)


class UnmultTest(unittest.TestCase):
    def test_black_background(self) -> None:
        arr = np.zeros((1, 3, 4), dtype=np.uint8)
        arr[0, 0] = (0, 0, 0, 255)
        arr[0, 1] = (128, 128, 128, 255)
        arr[0, 2] = (255, 255, 255, 255)
        out = fx.apply_effect("unmult", Image.fromarray(arr, mode="RGBA"), {})
        got = _arr(out)
        self.assertEqual(tuple(got[0, 0]), (0, 0, 0, 0))
        self.assertAlmostEqual(int(got[0, 1, 3]), 128, delta=2)
        self.assertEqual(tuple(got[0, 2]), (255, 255, 255, 255))

    def test_white_background(self) -> None:
        arr = np.zeros((1, 3, 4), dtype=np.uint8)
        arr[0, 0] = (255, 255, 255, 255)
        arr[0, 1] = (128, 128, 128, 255)
        arr[0, 2] = (0, 0, 0, 255)
        out = fx.apply_effect(
            "unmult", Image.fromarray(arr, mode="RGBA"),
            {"background_color": 1})
        got = _arr(out)
        self.assertEqual(tuple(got[0, 0]), (0, 0, 0, 0))
        self.assertAlmostEqual(int(got[0, 1, 3]), 128, delta=2)
        self.assertEqual(int(got[0, 1, 0]), 0)  # colour recovered: black
        self.assertEqual(tuple(got[0, 2]), (0, 0, 0, 255))

    def test_hard_cutoff(self) -> None:
        arr = np.zeros((1, 2, 4), dtype=np.uint8)
        arr[0, 0] = (128, 128, 128, 255)
        arr[0, 1] = (90, 90, 90, 255)
        out = fx.apply_effect(
            "unmult", Image.fromarray(arr, mode="RGBA"),
            {"black_level": 40.0, "softness": 0.0,
             "remove_color_matting": False})
        got = _arr(out)
        self.assertEqual(tuple(got[0, 0]), (128, 128, 128, 255))
        self.assertEqual(tuple(got[0, 1]), (0, 0, 0, 0))


class WireRemovalTest(unittest.TestCase):
    def _wire(self) -> Image.Image:
        arr = np.full((20, 20, 3), 128, dtype=np.uint8)
        arr[:, 10] = (0, 0, 0)
        return Image.fromarray(arr, mode="RGB")

    def test_wire_hidden_all_styles(self) -> None:
        for style in (0, 2, 3):
            with self.subTest(style=style):
                out = fx.apply_effect(
                    "wire_removal", self._wire(),
                    {"point_a": [10.5, 0.0], "point_b": [10.5, 20.0],
                     "removal_style": style, "thickness": 3.0})
                self.assertAlmostEqual(int(_arr(out)[10, 10, 0]), 128,
                                       delta=8)
                self.assertEqual(tuple(_arr(out)[10, 2]),
                                (128, 128, 128, 255))

    def test_removal_stays_between_points(self) -> None:
        out = fx.apply_effect(
            "wire_removal", self._wire(),
            {"point_a": [10.5, 5.0], "point_b": [10.5, 15.0],
             "removal_style": 0, "thickness": 3.0})
        self.assertAlmostEqual(int(_arr(out)[10, 10, 0]), 128, delta=8)
        self.assertEqual(tuple(_arr(out)[2, 10]), (0, 0, 0, 255))
        self.assertEqual(tuple(_arr(out)[18, 10]), (0, 0, 0, 255))

    def test_zero_thickness_passes_through(self) -> None:
        img = self._wire()
        out = fx.apply_effect(
            "wire_removal", img,
            {"point_a": [10.5, 0.0], "point_b": [10.5, 20.0],
             "thickness": 0.0})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))


class OcioFileTest(unittest.TestCase):
    def test_cube_swap_rb(self) -> None:
        img = Image.fromarray(np.array([[[255, 0, 0], [0, 255, 0],
                                         [0, 0, 255], [128, 64, 32]]],
                                       dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img, {"file": CUBE_SWAP_RB})
        got = _arr(out)
        self.assertEqual(tuple(got[0, 0]), (0, 0, 255))
        self.assertEqual(tuple(got[0, 1]), (0, 255, 0))
        self.assertEqual(tuple(got[0, 2]), (255, 0, 0))
        # Mid-tone: trilinear through the 2^3 table, R and B swapped.
        self.assertEqual(tuple(got[0, 3]), (32, 64, 128))

    def test_cube_identity_is_identity(self) -> None:
        img = Image.fromarray(np.array([[[17, 123, 240]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img, {"file": CUBE_IDENTITY_2})
        self.assertEqual(tuple(_arr(out)[0, 0]), (17, 123, 240))

    def test_tetrahedral_matches_trilinear_on_corners(self) -> None:
        img = Image.fromarray(np.array([[[255, 0, 0], [0, 0, 255]]],
                                       dtype=np.uint8))
        tri = fx.apply_effect("ocio_file", img,
                              {"file": CUBE_SWAP_RB, "interpolation": 1})
        tet = fx.apply_effect("ocio_file", img,
                              {"file": CUBE_SWAP_RB, "interpolation": 2})
        self.assertTrue(np.array_equal(_arr(tri), _arr(tet)))

    def test_nearest_is_nearest_corner(self) -> None:
        img = Image.fromarray(np.array([[[200, 10, 10]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": CUBE_SWAP_RB, "interpolation": 0})
        self.assertEqual(tuple(_arr(out)[0, 0]), (0, 0, 255))

    def test_inverse_undoes_forward(self) -> None:
        # A near-identity LUT (R x1.2): the Rust 3D inverse is a
        # fixed-point iteration x += (target - fwd(x)), which
        # CONVERGES for a mild diagonal map but DIVERGES for a
        # channel swap, so a swap LUT cannot roundtrip by inverse.
        cube = "\n".join([
            "LUT_3D_SIZE 2",
            "0.0 0.0 0.0", "1.2 0.0 0.0",
            "0.0 1.0 0.0", "1.2 1.0 0.0",
            "0.0 0.0 1.0", "1.2 0.0 1.0",
            "0.0 1.0 1.0", "1.2 1.0 1.0",
        ])
        img = Image.fromarray(np.array([[[200, 40, 90], [10, 250, 130]]],
                                       dtype=np.uint8))
        fwd = fx.apply_effect("ocio_file", img, {"file": cube})
        back = fx.apply_effect("ocio_file", fwd,
                               {"file": cube, "direction": 1})
        got = _arr(back).astype(np.int16)
        want = _arr(img).astype(np.int16)
        self.assertTrue((np.abs(got - want) <= 2).all())

    def test_3dl_parsed(self) -> None:
        # .3dl lattice, blue fastest, 2x2x2 identity table.
        text = "\n".join([
            "0 0 0", "0 0 255", "0 255 0", "0 255 255",
            "255 0 0", "255 0 255", "255 255 0", "255 255 255",
        ])
        img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "3dl"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (255, 0, 0))

    def test_spi3d_parsed(self) -> None:
        # .spi3d: SPILUT header, sizes, then "r g b R G B" rows (swap R/B).
        rows = [
            "0 0 0 0.0 0.0 0.0", "1 0 0 0.0 0.0 1.0",
            "0 1 0 0.0 1.0 0.0", "1 1 0 0.0 1.0 1.0",
            "0 0 1 1.0 0.0 0.0", "1 0 1 1.0 0.0 1.0",
            "0 1 1 1.0 1.0 0.0", "1 1 1 1.0 1.0 1.0",
        ]
        text = "SPILUT 1.0\n3 3\n2 2 2\n" + "\n".join(rows)
        img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "spi3d"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (0, 0, 255))

    def test_csp_parsed(self) -> None:
        # cineSpace .csp: header, kind, three identity shapers, 2x2x2
        # identity lattice (red fastest).
        shaper = "2\n0.0 1.0\n0.0 1.0\n"
        lattice = "\n".join([
            "0.0 0.0 0.0", "1.0 0.0 0.0", "0.0 1.0 0.0", "1.0 1.0 0.0",
            "0.0 0.0 1.0", "1.0 0.0 1.0", "0.0 1.0 1.0", "1.0 1.0 1.0",
        ])
        text = ("CSPLUTV100\n3D\n" + shaper * 3 + "2 2 2\n" + lattice)
        img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "csp"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (255, 0, 0))

    def test_spi1d_parsed(self) -> None:
        text = (
            "Version 1\n"
            "From 0.0 1.0\n"
            "Length 2\n"
            "Components 1\n"
            "{\n"
            "0.0\n"
            "1.0\n"
            "}\n"
        )
        img = Image.fromarray(np.array([[[17, 123, 240]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "spi1d"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (17, 123, 240))

    def test_spimtx_parsed(self) -> None:
        # .spimtx is exactly twelve bare numbers: three rows of
        # three matrix columns plus an offset (in 16-bit code values).
        text = (
            "0.0 0.0 1.0 0.0\n"
            "0.0 1.0 0.0 0.0\n"
            "1.0 0.0 0.0 0.0\n"
        )
        img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "spimtx"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (0, 0, 255))

    def test_cdl_file_parsed(self) -> None:
        text = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ColorCorrectionCollection xmlns="urn:ASC:CDL:v1.01">\n'
            '<ColorCorrection id="t">\n'
            "<SOPNode><Slope>2.0 1.0 1.0</Slope>"
            "<Offset>0.0 0.0 0.0</Offset>"
            "<Power>1.0 1.0 1.0</Power></SOPNode>\n"
            "<SatNode><Saturation>1.0</Saturation></SatNode>\n"
            "</ColorCorrection>\n"
            "</ColorCorrectionCollection>\n"
        )
        img = Image.fromarray(np.array([[[100, 200, 50]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img,
                              {"file": text, "format": "cdl"})
        self.assertEqual(tuple(_arr(out)[0, 0]), (200, 200, 50))

    def test_unparsable_lut_passes_through(self) -> None:
        img = _green_screen()
        out = fx.apply_effect("ocio_file", img, {"file": "not a lut at all"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_missing_file_passes_through(self) -> None:
        img = _green_screen()
        out = fx.apply_effect("ocio_file", img,
                              {"file": "/no/such/file.cube"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_file_path_reads(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "swap.cube"
            path.write_text(CUBE_SWAP_RB)
            img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
            out = fx.apply_effect("ocio_file", img, {"file": str(path)})
        self.assertEqual(tuple(_arr(out)[0, 0]), (0, 0, 255))


class OcioCdlTest(unittest.TestCase):
    def test_slope_offset_power_saturation(self) -> None:
        img = Image.fromarray(np.array([[[100, 100, 100], [200, 50, 50]]],
                                       dtype=np.uint8))
        out = fx.apply_effect("ocio_cdl", img, {"slope_red": 2.0})
        got = _arr(out)
        self.assertEqual(tuple(got[0, 0]), (200, 100, 100))
        self.assertEqual(tuple(got[0, 1]), (255, 50, 50))

    def test_saturation_zero_is_grey(self) -> None:
        img = Image.fromarray(np.array([[[200, 50, 50]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_cdl", img, {"saturation": 0.0})
        got = _arr(out)[0, 0]
        luma = round(0.2126 * 200 + 0.7152 * 50 + 0.0722 * 50)
        self.assertEqual((int(got[0]), int(got[1]), int(got[2])),
                         (luma, luma, luma))

    def test_inverse_undoes_forward(self) -> None:
        # The inverse is exact only inside the clamped range:
        # (100, 150, 200)'s blue is pushed past 1.0 by saturation 1.2
        # and the forward clamp destroys it; (100, 150, 120) stays in.
        img = Image.fromarray(np.array([[[100, 150, 120]]], dtype=np.uint8))
        kw = {"slope_red": 1.5, "slope_green": 0.8, "slope_blue": 1.2,
              "offset_red": 0.02, "offset_green": -0.01, "offset_blue": 0.03,
              "power_red": 0.9, "power_green": 1.1, "power_blue": 1.0,
              "saturation": 1.2}
        fwd = fx.apply_effect("ocio_cdl", img, kw)
        back = fx.apply_effect("ocio_cdl", fwd,
                               dict(kw, direction=1))
        got = _arr(back).astype(np.int16)
        want = _arr(img).astype(np.int16)
        self.assertTrue((np.abs(got - want) <= 2).all())


class OcioColorspaceTest(unittest.TestCase):
    def test_srgb_to_linear_to_srgb_roundtrip(self) -> None:
        img = Image.fromarray(np.array([[[128, 160, 90], [200, 90, 30]]],
                                       dtype=np.uint8))
        lin = fx.apply_effect(
            "ocio_colorspace", img,
            {"source": "sRGB", "destination": "Linear Rec.709 (sRGB)"})
        back = fx.apply_effect(
            "ocio_colorspace", lin,
            {"source": "Linear Rec.709 (sRGB)", "destination": "sRGB"})
        got = _arr(back).astype(np.int16)
        want = _arr(img).astype(np.int16)
        self.assertTrue((np.abs(got - want) <= 2).all())

    def test_srgb_to_linear_is_darker(self) -> None:
        img = Image.fromarray(np.array([[[128, 128, 128]]], dtype=np.uint8))
        out = fx.apply_effect(
            "ocio_colorspace", img,
            {"source": "sRGB", "destination": "Linear Rec.709 (sRGB)"})
        # sRGB 0.502 -> linear ~0.2156 -> 55/255.
        self.assertAlmostEqual(int(_arr(out)[0, 0, 0]), 55, delta=2)

    def test_same_space_is_identity(self) -> None:
        img = _green_screen()
        out = fx.apply_effect(
            "ocio_colorspace", img,
            {"source": "sRGB", "destination": "sRGB"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_unknown_space_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("ocio_colorspace", _green_screen(),
                            {"source": "Not A Space", "destination": "sRGB"})

    def test_custom_config_passes_through(self) -> None:
        # Upstream passes the pixels through when a custom config can't be
        # read (its host UI carries the warning); Devon matches that.
        img = _green_screen()
        out = fx.apply_effect("ocio_colorspace", img,
                              {"source": "sRGB", "destination": "sRGB",
                               "config": "Custom (.ocio file)"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))


class OcioDisplayTest(unittest.TestCase):
    def test_srgb_display_standard_is_identity(self) -> None:
        img = Image.fromarray(np.array([[[128, 160, 90]]], dtype=np.uint8))
        lin = fx.apply_effect(
            "ocio_colorspace", img,
            {"source": "sRGB", "destination": "Linear Rec.709 (sRGB)"})
        shown = fx.apply_effect(
            "ocio_display", lin,
            {"source": "Linear Rec.709 (sRGB)", "display": "sRGB",
             "view": "Standard"})
        got = _arr(shown).astype(np.int16)
        want = _arr(img).astype(np.int16)
        self.assertTrue((np.abs(got - want) <= 2).all())
        self.assertEqual(shown.size, img.size)

    def test_tone_mapped_compresses_highlights(self) -> None:
        bright = Image.fromarray(np.array([[[255, 255, 255]]], dtype=np.uint8))
        std = fx.apply_effect(
            "ocio_display", bright,
            {"source": "sRGB", "display": "sRGB", "view": "Standard"})
        tone = fx.apply_effect(
            "ocio_display", bright,
            {"source": "sRGB", "display": "sRGB", "view": "Tone Mapped"})
        self.assertLess(int(_arr(tone)[0, 0, 0]), int(_arr(std)[0, 0, 0]))


class OcioLookTest(unittest.TestCase):
    def test_no_look_passes_through(self) -> None:
        img = _green_screen()
        out = fx.apply_effect("ocio_look", img, {"look": "None"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_warm_warms(self) -> None:
        img = Image.fromarray(np.array([[[128, 128, 128]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_look", img,
                              {"look": "Warm", "source": "sRGB",
                               "destination": "sRGB"})
        got = _arr(out)[0, 0]
        self.assertGreater(int(got[0]), 128)
        self.assertLess(int(got[2]), 128)

    def test_cool_cools(self) -> None:
        img = Image.fromarray(np.array([[[128, 128, 128]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_look", img,
                              {"look": "Cool", "source": "sRGB",
                               "destination": "sRGB"})
        got = _arr(out)[0, 0]
        self.assertLess(int(got[0]), 128)
        self.assertGreater(int(got[2]), 128)

    def test_all_looks_run(self) -> None:
        img = _green_screen()
        for look in ("Warm", "Cool", "High Contrast", "Low Contrast",
                     "Desaturated", "Vivid"):
            out = fx.apply_effect("ocio_look", img, {"look": look})
            self.assertEqual(out.size, img.size)


class ColorStabilizerTest(unittest.TestCase):
    def _pair(self):
        """Input + reference (32x24) with uniform blocks around the three
        sample points (black (6,20), mid (16,12), white (26,4); radius 5).
        Input samples: black 100, mid 150, white 200.
        Reference samples: black 0, mid 180, white 200.
        The points sit so the radius-5 sample windows are disjoint:
        the old points' windows overlapped and the blocks bled into
        neighbouring samples (black read 18, mid read 183)."""
        def base(fill):
            return np.full((24, 32, 3), fill, dtype=np.uint8)

        inp = base(150)
        inp[15:24, 1:11] = 100    # black block around (6, 20)
        inp[0:9, 21:31] = 200     # white block around (26, 4)
        ref = base(150)
        ref[15:24, 1:11] = 0      # black block
        ref[7:17, 11:21] = 180    # mid block around (16, 12)
        ref[0:9, 21:31] = 200     # white block
        return (Image.fromarray(inp), Image.fromarray(ref))

    def test_no_reference_passes_through(self) -> None:
        img = _green_screen()
        out = fx.apply_effect("color_stabilizer", img, {})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_same_reference_unchanged(self) -> None:
        img = _green_screen()
        with tempfile.TemporaryDirectory() as d:
            ref = Path(d) / "ref.png"
            img.save(ref)
            out = fx.apply_effect("color_stabilizer", img,
                                  {"reference": str(ref)})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    POINTS = {"black_point": [6.0, 20.0], "mid_point": [16.0, 12.0],
              "white_point": [26.0, 4.0]}

    def test_brightness_offsets_from_black(self) -> None:
        img, ref = self._pair()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ref.png"
            ref.save(p)
            out = fx.apply_effect("color_stabilizer", img,
                                  dict({"reference": str(p), "mode": 0},
                                       **self.POINTS))
        # Offset = ref black (0) - input black (100) = -100.
        self.assertAlmostEqual(int(_arr(out)[12, 16, 0]), 50, delta=2)

    def test_levels_maps_black_white(self) -> None:
        img, ref = self._pair()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ref.png"
            ref.save(p)
            out = fx.apply_effect("color_stabilizer", img,
                                  dict({"reference": str(p), "mode": 1},
                                       **self.POINTS))
        # Mid pixel 150 -> 0 + (150-100) * (200-0) / (200-100) = 100.
        self.assertAlmostEqual(int(_arr(out)[12, 16, 0]), 100, delta=2)

    def test_curves_runs_through_samples(self) -> None:
        img, ref = self._pair()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ref.png"
            ref.save(p)
            out = fx.apply_effect("color_stabilizer", img,
                                  dict({"reference": str(p), "mode": 2},
                                       **self.POINTS))
        # Curve through (100,0), (150,180), (200,200) at 150 -> 180.
        self.assertAlmostEqual(int(_arr(out)[12, 16, 0]), 180, delta=2)


class ColorProfileConverterTest(unittest.TestCase):
    def test_srgb_to_srgb_identity(self) -> None:
        img = _green_screen()
        out = fx.apply_effect(
            "color_profile_converter", img,
            {"source": "sRGB IEC61966-2.1",
             "destination": "sRGB IEC61966-2.1"})
        self.assertTrue(np.array_equal(_arr(out), _arr(img)))

    def test_srgb_to_acescg_roundtrip(self) -> None:
        img = Image.fromarray(np.array([[[128, 160, 90], [200, 90, 30]]],
                                       dtype=np.uint8))
        cg = fx.apply_effect(
            "color_profile_converter", img,
            {"source": "sRGB IEC61966-2.1", "destination": "ACEScg"})
        back = fx.apply_effect(
            "color_profile_converter", cg,
            {"source": "ACEScg", "destination": "sRGB IEC61966-2.1"})
        got = _arr(back).astype(np.int16)
        want = _arr(img).astype(np.int16)
        self.assertTrue((np.abs(got - want) <= 3).all())

    def test_unknown_profile_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("color_profile_converter", _green_screen(),
                            {"source": "Not A Profile",
                             "destination": "sRGB IEC61966-2.1"})


class ParamValidationTest(unittest.TestCase):
    def test_unknown_param_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("linear_color_key", _green_screen(),
                            {"no_such_param": 1.0})

    def test_out_of_range_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("linear_color_key", _green_screen(),
                            {"tolerance": 200.0})

    def test_bad_color_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("linear_color_key", _green_screen(),
                            {"key_color": [0, 200]})
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("linear_color_key", _green_screen(),
                            {"key_color": [0, 300, 0]})

    def test_bad_enum_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("keylight", _green_screen(),
                            {"view": "Not A View"})
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("keylight", _green_screen(), {"view": 99})

    def test_bool_param_accepts_bool(self) -> None:
        out = fx.apply_effect("extract_key", _grey_ramp(),
                              {"invert": True})
        self.assertEqual(out.size, _grey_ramp().size)

    def test_non_bool_for_bool_raises(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("extract_key", _grey_ramp(), {"invert": 1})

    def test_numeric_string_rejected(self) -> None:
        with self.assertRaises(fx.EffectError):
            fx.apply_effect("linear_color_key", _green_screen(),
                            {"tolerance": "10"})

    def test_string_param_accepts_inline_and_file(self) -> None:
        img = Image.fromarray(np.array([[[255, 0, 0]]], dtype=np.uint8))
        out = fx.apply_effect("ocio_file", img, {"file": CUBE_SWAP_RB})
        self.assertEqual(tuple(_arr(out)[0, 0]), (0, 0, 255))


class RegistryTest(unittest.TestCase):
    NEW_EFFECTS = [
        "linear_color_key", "color_key", "luma_key",
        "color_difference_key", "color_range_key", "extract_key",
        "screen_key", "spill_suppressor", "advanced_spill_suppressor",
        "key_cleaner", "keylight", "difference_matte", "inner_outer_key",
        "unmult", "wire_removal",
        "ocio_file", "ocio_cdl", "ocio_colorspace", "ocio_display",
        "ocio_look", "color_stabilizer", "color_profile_converter",
    ]

    def test_all_new_effects_listed(self) -> None:
        names = fx.list_effects()
        for name in self.NEW_EFFECTS:
            self.assertIn(name, names)
        self.assertEqual(len(names), 43)

    def test_upstream_ids_recorded(self) -> None:
        from nomorals.media.effects.keying import UPSTREAM_IDS as KEY_IDS
        from nomorals.media.effects.lut import UPSTREAM_IDS as LUT_IDS
        self.assertEqual(KEY_IDS["keylight"], "ec.keying.keylight")
        self.assertEqual(KEY_IDS["linear_color_key"], "ec.key.linearcolor")
        self.assertEqual(LUT_IDS["ocio_file"], "ec.color.ociofile")
        self.assertEqual(LUT_IDS["ocio_cdl"], "ec.color.ociocdl")

    def test_effect_params_describe_typed_params(self) -> None:
        keylight = fx.effect_params("keylight")
        self.assertEqual(keylight["screen_color"]["kind"], "color")
        self.assertEqual(keylight["view"]["kind"], "enum")
        self.assertIn("Screen Matte", keylight["view"]["options"])
        self.assertEqual(keylight["lock_biases_together"]["kind"], "boolean")
        self.assertEqual(
            fx.effect_params("inner_outer_key")["foreground"]["kind"],
            "rect")
        self.assertEqual(
            fx.effect_params("difference_matte")["plate"]["kind"], "string")
        self.assertEqual(
            fx.effect_params("wire_removal")["point_a"]["kind"], "point")
        # Existing effects keep the old shape.
        old = fx.effect_params("chroma_key")
        self.assertNotIn("kind", old["threshold"])

    def test_all_new_effects_deterministic_with_defaults(self) -> None:
        img = Image.new("RGB", (32, 24), (40, 180, 60))
        for name in self.NEW_EFFECTS:
            with self.subTest(effect=name):
                a = fx.apply_effect(name, img, {})
                b = fx.apply_effect(name, img, {})
                self.assertEqual(a.size, img.size)
                self.assertTrue(np.array_equal(_arr(a), _arr(b)),
                                f"{name} not deterministic")


class CompositionKeyframeTest(unittest.TestCase):
    def test_keyframed_effect_param_resolves_over_time(self) -> None:
        from nomorals.media.effects.composition import (
            Composition,
            Layer,
            PropertyTrack,
            render_composition,
        )
        # The layer is RED, far from the green key: tolerance is a
        # key RADIUS (the Rust matte is (d - tol) / soft), so an
        # exact-key-colour green layer is transparent at EVERY
        # tolerance and proves nothing. Red at d ~= 0.598 is opaque
        # at tolerance 0 and keyed out at tolerance 90.
        track = PropertyTrack("tolerance")
        track.add(0.0, 0.0)
        track.add(1.0, 90.0)
        comp = Composition(32, 24)
        layer = Layer(kind="solid", color=(200, 30, 30), size=(32, 24),
                      effects=[{"name": "linear_color_key",
                                "params": {"key_color": [0, 200, 0],
                                           "tolerance": track}}])
        comp.add_layer(layer)
        early = render_composition(comp, 0.0)
        late = render_composition(comp, 1.0)
        # At t=0 tolerance 0: the red layer is fully opaque.
        # At t=1 tolerance 90: the red layer is keyed out.
        self.assertEqual(tuple(np.asarray(early)[12, 16]),
                         (200, 30, 30, 255))
        self.assertTrue(
            np.array_equal(np.asarray(late), np.zeros((24, 32, 4),
                                                       dtype=np.uint8)))

    def test_effect_tracks_survive_dict_roundtrip(self) -> None:
        import json

        from nomorals.media.effects.composition import Composition, Layer, PropertyTrack
        track = PropertyTrack("tolerance")
        track.add(0.0, 0.0)
        track.add(1.0, 90.0)
        comp = Composition(32, 24)
        layer = Layer(kind="solid", color=(200, 30, 30), size=(32, 24),
                      effects=[{"name": "linear_color_key",
                                "params": {"key_color": [0, 200, 0],
                                           "tolerance": track}}])
        comp.add_layer(layer)
        back = Composition.from_dict(json.loads(json.dumps(comp.to_dict())))
        track = back.layers[0].effects[0]["params"]["tolerance"]
        self.assertIsInstance(track, PropertyTrack)
        self.assertEqual(track.sample(0.0), 0.0)
        self.assertEqual(track.sample(1.0), 90.0)


class EffectToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _registry(self):
        from nomorals.tools.registry import ToolRegistry
        reg = ToolRegistry(SimpleNamespace(
            settings=SimpleNamespace(home_path=self.tmp)))
        reg.register_builtins()
        return reg

    def test_effectcraft_tool_lists_new_effects(self) -> None:
        reg = self._registry()
        tool = reg._tools["effectcraft"].fn
        listed = tool(action="list_effects")
        self.assertTrue(listed["ok"])
        names = {e["name"] for e in listed["effects"]}
        self.assertIn("keylight", names)
        self.assertIn("ocio_file", names)
        self.assertIn("linear_color_key", names)

    def test_effectcraft_tool_validates_keylight(self) -> None:
        reg = self._registry()
        tool = reg._tools["effectcraft"].fn
        # `name` is the composition, `effect` the effect name: create
        # the composition and a layer first, then attach the effect.
        self.assertTrue(tool(action="create", name="comp1")["ok"])
        self.assertTrue(tool(action="add_layer", name="comp1",
                             kind="solid", color=[0, 200, 0])["ok"])
        res = tool(action="effect", name="comp1", layer=0,
                   effect="keylight",
                   params=json.dumps({"screen_color": [0, 255, 0]}))
        self.assertTrue(res["ok"], res)


if __name__ == "__main__":
    unittest.main()
