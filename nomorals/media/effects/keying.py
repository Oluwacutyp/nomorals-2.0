"""Keying family — a real port of EffectCraft's keying modules.

Upstream: ``crates/effects/src/keying.rs`` (linear color key, color
key, luma key, color difference key, color range key, extract,
screen key, spill suppression, advanced spill suppression, key
cleaner), ``keying2.rs`` (difference matte, inner/outer key,
unmult, wire removal) and ``keylight.rs`` (Keylight 1.2). The
upstream ids are recorded in :data:`UPSTREAM_IDS`; the module
docstring of each effect names its id.

Internals mirror the Rust ``Image``/``Plane`` shapes: images are
float64 arrays of shape ``(H, W, 4)`` in ``[0, 1]`` with
PREMULTIPLIED colour, exactly like the upstream ``[f32; 4]`` pixels
(``premul(c, a) = [c * a, a]``). Effects that return an alpha (the
keyers) return RGBA; the colour-only suppressors return RGBA too
(Devon effects are RGB-or-RGBA images and the composition keeps the
alpha a keyer produced).

Honest adaptations, all documented where they occur:

* Keylight's inside/outside masks do not exist in Devon's
  still-image registry, so the masks default to none — exactly as
  the Rust code behaves when no mask layer is selected.
* ``difference_matte`` takes a ``plate`` file path instead of a
  layer reference; with no plate it passes the image through (the
  Rust difference-against-self is a host-model artifact, not a
  behaviour worth copying).
* ``inner_outer_key`` takes foreground/background rects instead of
  mask layers; cleanup brush strokes have no still-image path and
  are omitted.
* ``wire_removal``'s Frame Offset style falls back to Displace
  when no neighbour frame exists — exactly as the Rust code does.
* Morphology uses the Rust 3-box Gaussian (implemented in NumPy)
  and a square min/max over a separable window (the Rust van Herk
  min/max has the same square-window result).
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image

from ._params import boolean, check_params, color, enum, num, point, rect

__all__ = ["UPSTREAM_IDS", "EFFECTS", "PARAM_SPECS"]

UPSTREAM_IDS = {
    "linear_color_key": "ec.key.linearcolor",
    "color_key": "ec.key.colorkey",
    "luma_key": "ec.key.luma",
    "color_difference_key": "ec.key.colordifference",
    "color_range_key": "ec.key.colorrange",
    "extract_key": "ec.key.extract",
    "screen_key": "ec.key.screen",
    "spill_suppressor": "ec.key.spill",
    "advanced_spill_suppressor": "ec.key.advancedspill",
    "key_cleaner": "ec.key.keycleaner",
    "keylight": "ec.keying.keylight",
    "difference_matte": "ec.key.differencematte",
    "inner_outer_key": "ec.key.innerouter",
    "unmult": "ec.key.unmult",
    "wire_removal": "ec.key.ccsimplewireremoval",
}

# -- parameter specs --------------------------------------------------------

_KEY_VIEWS = ["Final Output", "Source Only", "Matte Only"]
_SUPPRESS = ["None", "Red", "Green", "Blue", "Cyan", "Magenta", "Yellow"]
_REPLACE = ["None", "Source", "Hard Colour", "Soft Colour"]
_CROP_METHODS = ["Colour", "Repeat", "Reflect", "Wrap"]
_KEYLIGHT_VIEWS = [
    "Source", "Source Alpha", "Corrected Source", "Colour Correction Edges",
    "Screen Matte", "Inside Mask", "Outside Mask", "Combined Matte",
    "Status", "Intermediate Result", "Final Result",
]
_COLOR_DIFF_VIEWS = [
    "Source", "Uncorrected Matte Partial A", "Corrected Matte Partial A",
    "Uncorrected Matte Partial B", "Corrected Matte Partial B",
    "Uncorrected Matte", "Corrected Matte", "Final Output",
    "[A, B, Matte] Corrected, Final",
]

PARAM_SPECS = {
    "linear_color_key": {
        "view": enum("Final Output", _KEY_VIEWS),
        "key_color": color([0, 0, 255]),
        "match_colors": enum("Using RGB", ["Using RGB", "Using Hue", "Using Chroma"]),
        "tolerance": num(10.0, 0.0, 100.0),
        "softness": num(10.0, 0.0, 100.0),
        "key_operation": enum("Key Colors", ["Key Colors", "Keep Colors"]),
    },
    "color_key": {
        "key_color": color([0, 0, 255]),
        "color_tolerance": num(0.0, 0.0, 255.0),
        "edge_thin": num(0.0, -5.0, 5.0),
        "edge_feather": num(0.0, 0.0, 100.0),
    },
    "luma_key": {
        "key_type": enum("Key Out Darker", ["Key Out Brighter", "Key Out Darker",
                                             "Key Out Similar", "Key Out Dissimilar"]),
        "threshold": num(0.0, 0.0, 255.0),
        "tolerance": num(0.0, 0.0, 255.0),
        "edge_thin": num(0.0, -5.0, 5.0),
        "edge_feather": num(0.0, 0.0, 100.0),
    },
    "color_difference_key": {
        "view": enum("Final Output", _COLOR_DIFF_VIEWS),
        "key_color": color([0, 0, 255]),
        "color_matching_accuracy": enum("Faster", ["Faster", "More Accurate"]),
        "partial_a_in_black": num(0.0, 0.0, 255.0),
        "partial_a_in_white": num(255.0, 0.0, 255.0),
        "partial_a_gamma": num(1.0, 0.01, 10.0),
        "partial_a_out_black": num(0.0, 0.0, 255.0),
        "partial_a_out_white": num(255.0, 0.0, 255.0),
        "partial_b_in_black": num(0.0, 0.0, 255.0),
        "partial_b_in_white": num(255.0, 0.0, 255.0),
        "partial_b_gamma": num(1.0, 0.01, 10.0),
        "partial_b_out_black": num(0.0, 0.0, 255.0),
        "partial_b_out_white": num(255.0, 0.0, 255.0),
        "black_level": num(0.0, 0.0, 255.0),
        "white_level": num(255.0, 0.0, 255.0),
        "gamma": num(1.0, 0.01, 10.0),
    },
    "color_range_key": {
        "fuzziness": num(0.0, 0.0, 255.0),
        "color_space": enum("Lab", ["Lab", "YUV", "RGB"]),
        "min_l": num(0.0, 0.0, 255.0),
        "max_l": num(255.0, 0.0, 255.0),
        "min_a": num(0.0, 0.0, 255.0),
        "max_a": num(100.0, 0.0, 255.0),
        "min_b": num(128.0, 0.0, 255.0),
        "max_b": num(255.0, 0.0, 255.0),
    },
    "extract_key": {
        "channel": enum("Luminance", ["Luminance", "Red", "Green", "Blue", "Alpha"]),
        "black_point": num(0.0, 0.0, 255.0),
        "white_point": num(255.0, 0.0, 255.0),
        "black_softness": num(0.0, 0.0, 255.0),
        "white_softness": num(0.0, 0.0, 255.0),
        "invert": boolean(False),
    },
    "screen_key": {
        "view": enum("Final Result", ["Final Result", "Screen Matte", "Status", "Source"]),
        "screen_color": color([38, 191, 64]),
        "screen_gain": num(100.0, 0.0, 200.0),
        "screen_balance": num(50.0, 0.0, 100.0),
        "despill": num(100.0, 0.0, 100.0),
        "clip_black": num(0.0, 0.0, 100.0),
        "clip_white": num(100.0, 0.0, 100.0),
        "screen_preblur": num(0.0, 0.0, 100.0),
        "screen_shrink_grow": num(0.0, -50.0, 50.0),
        "screen_softness": num(0.0, 0.0, 100.0),
        "edge_color": enum("Screen Subtract", ["Screen Subtract", "Source"]),
    },
    "spill_suppressor": {
        "color_to_suppress": color([0, 0, 255]),
        "color_accuracy": enum("Faster", ["Faster", "Better"]),
        "suppression": num(100.0, 0.0, 200.0),
    },
    "advanced_spill_suppressor": {
        "method": enum("Standard", ["Standard", "Ultra"]),
        "suppression": num(100.0, 0.0, 200.0),
        "ultra_key_color": color([0, 255, 0]),
        "ultra_tolerance": num(50.0, 0.0, 100.0),
        "ultra_desaturate": num(0.0, 0.0, 100.0),
        "ultra_spill_range": num(50.0, 0.0, 100.0),
        "ultra_spill_color_correction": num(0.0, 0.0, 100.0),
        "ultra_luma_correction": num(0.0, 0.0, 100.0),
    },
    "key_cleaner": {
        "additional_edge_radius": num(3.0, 0.0, 100.0),
        "reduce_chatter": boolean(False),
        "alpha_contrast": num(100.0, 100.0, 500.0),
        "strength": num(100.0, 0.0, 100.0),
    },
    "keylight": {
        "view": enum("Final Result", _KEYLIGHT_VIEWS),
        "unpremultiply_result": boolean(True),
        "screen_color": color([0, 255, 0]),
        "screen_gain": num(100.0, 0.0, 200.0),
        "screen_balance": num(50.0, 0.0, 100.0),
        "despill_bias": color([128, 128, 128]),
        "alpha_bias": color([128, 128, 128]),
        "lock_biases_together": boolean(True),
        "screen_preblur": num(0.0, 0.0, 100.0),
        "screen_matte_clip_black": num(0.0, 0.0, 100.0),
        "screen_matte_clip_white": num(100.0, 0.0, 100.0),
        "clip_rollback": num(0.0, 0.0, 100.0),
        "screen_matte_shrink_grow": num(0.0, -100.0, 100.0),
        "screen_matte_softness": num(0.0, 0.0, 100.0),
        "despot_black": num(0.0, 0.0, 100.0),
        "despot_white": num(0.0, 0.0, 100.0),
        "replace_method": enum("Soft Colour", _REPLACE),
        "replace_colour": color([128, 128, 128]),
        "inside_replace_method": enum("Source", _REPLACE),
        "inside_replace_colour": color([128, 128, 128]),
        "source_alpha": enum("Normal", ["Ignore", "Add to Inside Mask", "Normal"]),
        "fg_enable_correction": boolean(False),
        "fg_saturation": num(100.0, 0.0, 400.0),
        "fg_contrast": num(0.0, -100.0, 100.0),
        "fg_brightness": num(0.0, -100.0, 100.0),
        "fg_colour_suppression": enum("None", _SUPPRESS),
        "fg_suppression_balance": num(50.0, 0.0, 100.0),
        "fg_suppression_amount": num(0.0, 0.0, 100.0),
        "fg_colour_balance_hue": num(0.0, -360.0, 360.0),
        "fg_colour_balance_saturation": num(0.0, 0.0, 100.0),
        "edge_enable_correction": boolean(False),
        "edge_hardness": num(0.0, 0.0, 100.0),
        "edge_softness": num(0.0, 0.0, 100.0),
        "edge_grow": num(1.0, 0.0, 100.0),
        "edge_saturation": num(100.0, 0.0, 400.0),
        "edge_contrast": num(0.0, -100.0, 100.0),
        "edge_brightness": num(0.0, -100.0, 100.0),
        "edge_colour_suppression": enum("None", _SUPPRESS),
        "edge_suppression_balance": num(50.0, 0.0, 100.0),
        "edge_suppression_amount": num(0.0, 0.0, 100.0),
        "edge_colour_balance_hue": num(0.0, -360.0, 360.0),
        "edge_colour_balance_saturation": num(0.0, 0.0, 100.0),
        "crop_x_method": enum("Colour", _CROP_METHODS),
        "crop_y_method": enum("Colour", _CROP_METHODS),
        "edge_colour": color([0, 0, 0]),
        "edge_colour_alpha": num(0.0, 0.0, 100.0),
        "crop_left": num(0.0, 0.0, 100.0),
        "crop_right": num(0.0, 0.0, 100.0),
        "crop_top": num(0.0, 0.0, 100.0),
        "crop_bottom": num(0.0, 0.0, 100.0),
    },
    "difference_matte": {
        "view": enum("Final Output", _KEY_VIEWS),
        "plate": {"kind": "string", "default": ""},
        "if_layer_sizes_differ": enum("Center", ["Center", "Stretch to Fit"]),
        "matching_tolerance": num(15.0, 0.0, 100.0),
        "matching_softness": num(0.0, 0.0, 100.0),
        "blur_before_difference": num(0.0, 0.0, 1000.0),
    },
    "inner_outer_key": {
        "foreground": rect([0.0, 0.0, 0.0, 0.0]),
        "background": rect([0.0, 0.0, 0.0, 0.0]),
        "single_mask_highlight_radius": num(0.0, 0.0, 100.0),
        "edge_thin": num(0.0, -10.0, 10.0),
        "edge_feather": num(0.0, 0.0, 100.0),
        "edge_threshold": num(0.0, 0.0, 100.0),
        "invert_extraction": boolean(False),
        "blend_with_original": num(0.0, 0.0, 100.0),
    },
    "unmult": {
        "background_color": enum("Black", ["Black", "White"]),
        "black_level": num(0.0, 0.0, 100.0),
        "white_level": num(100.0, 0.0, 100.0),
        "softness": num(100.0, 0.0, 100.0),
        "remove_color_matting": boolean(True),
        "clip_hdr_results": boolean(True),
    },
    "wire_removal": {
        "point_a": point([0.25, 0.25]),
        "point_b": point([0.75, 0.75]),
        "removal_style": enum("Displace", ["Fade", "Frame Offset", "Displace",
                                            "Displace Horizontal"]),
        "thickness": num(5.0, 0.0, 100.0),
        "slope": num(0.0, 0.0, 100.0),
        "mirror_blend": num(0.0, 0.0, 100.0),
        "frame_offset": num(0.0, -100.0, 100.0),
    },
}


# -- image / plane helpers --------------------------------------------------

def _load(img: Image.Image) -> np.ndarray:
    """PIL image -> premultiplied float64 (H, W, 4) in [0, 1]."""
    rgba = img.convert("RGBA") if img.mode != "RGBA" else img
    arr = np.asarray(rgba).astype(np.float64) / 255.0
    out = arr.copy()
    out[..., :3] *= out[..., 3:4]
    return out


def _straight(premul: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unpremultiply: returns (straight rgb (H, W, 3), alpha (H, W))."""
    a = premul[..., 3]
    c = np.zeros(premul.shape[:2] + (3,), dtype=np.float64)
    mask = a > 1e-6
    c[mask] = premul[mask][:, :3] / a[mask][:, None]
    return c, a


def _premul(c: np.ndarray, a: np.ndarray) -> np.ndarray:
    out = np.zeros(c.shape[:2] + (4,), dtype=np.float64)
    out[..., :3] = c * a[..., None]
    out[..., 3] = a
    return out


def _save_rgba(premul: np.ndarray) -> Image.Image:
    """Premultiplied float64 -> PIL RGBA (round-to-nearest on 8-bit)."""
    a = np.clip(premul[..., 3], 0.0, 1.0)
    c = np.zeros(premul.shape[:2] + (3,), dtype=np.float64)
    mask = a > 1e-6
    c[mask] = premul[mask][:, :3] / a[mask][:, None]
    rgba = np.zeros(premul.shape[:2] + (4,), dtype=np.float64)
    rgba[..., :3] = np.clip(c, 0.0, 1.0)
    rgba[..., 3] = a
    return Image.fromarray((rgba * 255.0 + 0.5).astype(np.uint8), "RGBA")


def _apply_matte_view(premul: np.ndarray, matte: np.ndarray,
                      view: int) -> np.ndarray:
    """Upstream ``apply_matte``: 1 = source only, 2 = matte only."""
    matte = np.clip(matte, 0.0, 1.0)
    if view == 1:
        return premul
    if view == 2:
        a = premul[..., 3] * matte
        out = np.zeros_like(premul)
        out[..., 0] = a
        out[..., 1] = a
        out[..., 2] = a
        out[..., 3] = 1.0
        return out
    return premul * matte[..., None]


def _box_radii(sigma: float) -> list[int]:
    """Rust ``box_radii``: three box radii approximating ``sigma``."""
    w_ideal = math.sqrt(12.0 * sigma * sigma / 3.0 + 1.0)
    wl = math.floor(w_ideal)
    if wl % 2 == 0:
        wl -= 1
    wu = wl + 2
    m_ideal = (12.0 * sigma * sigma - 3.0 * wl * wl - 12.0 * wl - 9.0) / (
        -4.0 * wl - 4.0)
    m = int(round(m_ideal))
    radii = []
    for i in range(3):
        w = wl if i < m else wu
        radii.append(max(0, (w - 1) // 2))
    return radii


def _box_axis(a: np.ndarray, r: int, axis: int) -> np.ndarray:
    """One sliding-mean box pass of radius ``r`` along ``axis``.

    Edges repeat (Rust ``box_row`` clamps the index); accumulation
    is float64, exactly as the Rust f64 accumulator.
    """
    if r == 0:
        return a
    pad_width = [(r, r) if i == axis else (0, 0) for i in range(a.ndim)]
    padded = np.pad(a, pad_width, mode="edge")
    csum = np.cumsum(padded, axis=axis)
    c0 = np.concatenate(
        [np.zeros_like(np.take(csum, [0], axis=axis)), csum], axis=axis)
    n = a.shape[axis]
    hi = np.take(c0, range(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c0, range(0, n), axis=axis)
    return (hi - lo) / (2 * r + 1)


def _gauss_plane(plane: np.ndarray, sx: float, sy: float) -> np.ndarray:
    """Rust ``gauss_plane``: three box passes per axis, or identity."""
    out = plane
    if sx > 0.05:
        for r in _box_radii(sx):
            out = _box_axis(out, r, axis=1)
    if sy > 0.05:
        for r in _box_radii(sy):
            out = _box_axis(out, r, axis=0)
    return out


def _gauss_image(premul: np.ndarray, sx: float, sy: float) -> np.ndarray:
    """Blur every channel of a premultiplied image."""
    out = premul
    if sx > 0.05:
        for r in _box_radii(sx):
            out = _box_axis(out, r, axis=1)
    if sy > 0.05:
        for r in _box_radii(sy):
            out = _box_axis(out, r, axis=0)
    return out


def _morph_plane(plane: np.ndarray, r: int, dilate: bool) -> np.ndarray:
    """Square min/max over a window of radius ``r`` (Rust ``morph_plane``)."""
    if r <= 0:
        return plane
    padded = np.pad(plane, r, mode="edge")
    view = np.lib.stride_tricks.sliding_window_view(padded, 2 * r + 1, axis=1)
    view = np.lib.stride_tricks.sliding_window_view(view, 2 * r + 1, axis=0)
    if dilate:
        return view.max(axis=(-1, -2))
    return view.min(axis=(-1, -2))


def _morph_frac(plane: np.ndarray, radius: float, dilate: bool) -> np.ndarray:
    """Rust ``morph_frac``: integer part plus a fractional blend."""
    r = max(0.0, radius)
    r0 = int(math.floor(r))
    t = r - r0
    base = _morph_plane(plane, r0, dilate)
    if t > 0.001:
        return base * (1.0 - t) + _morph_plane(plane, r0 + 1, dilate) * t
    return base


def _thin_feather(matte: np.ndarray, thin: float, feather: float) -> np.ndarray:
    """Upstream ``thin_feather``: thin>0 erodes, thin<0 grows, then blur."""
    out = matte
    if thin > 0:
        out = _morph_frac(out, thin, False)
    elif thin < 0:
        out = _morph_frac(out, -thin, True)
    if feather > 0:
        out = _gauss_plane(out, feather * 0.5, feather * 0.5)
    return out


def _smoothstep(e0: float, e1: float, x: np.ndarray) -> np.ndarray:
    if abs(e1 - e0) < 1e-9:
        return np.where(x < e0, 0.0, 1.0)
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _gather(rgb: np.ndarray, idx: np.ndarray) -> np.ndarray:
    """``rgb[..., idx]`` — works for a single colour or a whole image,
    and for a scalar index (one key colour) or a per-pixel index."""
    if rgb.ndim == 1:
        return rgb[idx]
    if idx.ndim == 0:
        idx = np.full(rgb.shape[:2], idx)
    return np.take_along_axis(rgb, idx[..., None], axis=2)[..., 0]


def _primary_indices(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Upstream ``primary`` (keying.rs): fixed other-channel pairs.

    ``pi`` is the largest channel with the tie-break
    green-first-then-blue; ``o1``/``o2`` are fixed per ``pi``:
    0 -> (1, 2), 1 -> (0, 2), 2 -> (0, 1).
    """
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    pi = np.where((g >= r) & (g >= b), 1, np.where(b >= r, 2, 0))
    o1 = np.where(pi == 0, 1, 0)
    o2 = np.where(pi == 0, 2, np.where(pi == 1, 2, 1))
    return pi, o1, o2


def _primary_sorted_indices(s: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Keylight's ``primary``: ``o1``/``o2`` are the other two channels
    sorted larger-first."""
    pi, _, _ = _primary_indices(s)
    a = np.where(pi == 0, 1, 0)
    bidx = np.where(pi == 0, 2, np.where(pi == 1, 2, 1))
    va, vb = _gather(s, a), _gather(s, bidx)
    o1 = np.where(va >= vb, a, bidx)
    o2 = np.where(va >= vb, bidx, a)
    return pi, o1, o2


def _luminance(rgb: np.ndarray) -> np.ndarray:
    """Rec.709 luminance."""
    return rgb[..., 0] * 0.2126 + rgb[..., 1] * 0.7152 + rgb[..., 2] * 0.0722


def _luma_601(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114


def _srgb_to_linear(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.04045, v / 12.92,
                    ((v + 0.055) / 1.055) ** 2.4)


def _rgb_to_hsl(rgb: np.ndarray) -> np.ndarray:
    """Vectorised rgb->hsl; hue in [0, 1)."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    lum = (mx + mn) / 2.0
    d = mx - mn
    s = np.zeros_like(lum)
    nonzero = d > 0
    s[nonzero] = np.where(
        lum[nonzero] > 0.5,
        d[nonzero] / (2.0 - mx[nonzero] - mn[nonzero]),
        d[nonzero] / (mx[nonzero] + mn[nonzero]))
    h = np.zeros_like(lum)
    rc = np.where(d > 0, (mx - r) / np.where(d > 0, d, 1.0), 0.0)
    gc = np.where(d > 0, (mx - g) / np.where(d > 0, d, 1.0), 0.0)
    bc = np.where(d > 0, (mx - b) / np.where(d > 0, d, 1.0), 0.0)
    h = np.where((mx == r) & nonzero, bc - gc,
                 np.where((mx == g) & nonzero, 2.0 + rc - bc,
                          np.where((mx == b) & nonzero, 4.0 + gc - rc, h)))
    h = (h / 6.0) % 1.0
    return np.stack([h, s, lum], axis=-1)


def _hue_dist(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Upstream ``hue_dist``: 1.0 when the pixel is desaturated."""
    ha, sa = _rgb_to_hsl(a)[..., 0], _rgb_to_hsl(a)[..., 1]
    hb = _rgb_to_hsl(b)[..., 0]
    diff = np.abs(ha - hb)
    dist = np.minimum(diff, 1.0 - diff) * 2.0
    return np.where(sa < 0.02, 1.0, dist)


def _chroma(rgb: np.ndarray) -> np.ndarray:
    """Upstream ``chroma``: [r/s, g/s] with s = r+g+b, or [1/3, 1/3]."""
    s = rgb[..., :3].sum(axis=2, keepdims=True)
    out = np.where(s > 1e-6, rgb[..., :2] / np.where(s > 1e-6, s, 1.0),
                   np.full_like(rgb[..., :2], 1.0 / 3.0))
    return out


def _secondary(rgb: np.ndarray, o1: np.ndarray, o2: np.ndarray,
               bal: float) -> np.ndarray:
    """Upstream ``secondary``: balance-weighted mix of the other two."""
    v1, v2 = _gather(rgb, o1), _gather(rgb, o2)
    hi, lo = np.maximum(v1, v2), np.minimum(v1, v2)
    return bal * hi + (1.0 - bal) * lo


def _screen_diff(rgb: np.ndarray, pi: np.ndarray, o1: np.ndarray,
                 o2: np.ndarray, bal: float) -> np.ndarray:
    return _gather(rgb, pi) - _secondary(rgb, o1, o2, bal)


def _neutralise(rgb: np.ndarray, bias: np.ndarray) -> np.ndarray:
    """Upstream ``neutralise``: scale so the bias colour reads grey."""
    lum = _luminance(bias)
    scale = np.array([lum / max(bias[i], 1e-4) for i in range(3)])
    return rgb * scale


def _matte_levels(v: np.ndarray, in_b: float, in_w: float, gamma: float,
                  out_b: float, out_w: float) -> np.ndarray:
    t = np.clip((v - in_b / 255.0)
                / (max((in_w - in_b) / 255.0, 1e-4)), 0.0, 1.0)
    t = t ** (1.0 / max(gamma, 0.01))
    return np.clip(out_b / 255.0 + t * (out_w - out_b) / 255.0, 0.0, 1.0)


def _rect_plane(w: int, h: int, rect: tuple[float, float, float, float]
                ) -> np.ndarray:
    x0, y0, x1, y1 = rect[0] * w, rect[1] * h, rect[2] * w, rect[3] * h
    xs = np.arange(w, dtype=np.float64) + 0.5
    ys = np.arange(h, dtype=np.float64) + 0.5
    inside_x = (xs >= x0) & (xs < x1)
    inside_y = (ys >= y0) & (ys < y1)
    return np.outer(inside_y, inside_x).astype(np.float64)


def _rect_sdf(w: int, h: int, rect: tuple[float, float, float, float]
              ) -> np.ndarray:
    """Signed distance to a rect in pixels; positive inside."""
    x0, y0, x1, y1 = rect[0] * w, rect[1] * h, rect[2] * w, rect[3] * h
    xs = np.arange(w, dtype=np.float64) + 0.5
    ys = np.arange(h, dtype=np.float64) + 0.5
    xx, yy = np.meshgrid(xs, ys)
    dx = np.maximum(np.maximum(x0 - xx, xx - x1), 0.0)
    dy = np.maximum(np.maximum(y0 - yy, yy - y1), 0.0)
    outside = np.sqrt(dx * dx + dy * dy)
    inside = np.minimum(np.minimum(xx - x0, x1 - xx),
                        np.minimum(yy - y0, y1 - yy))
    within = (xx >= x0) & (xx <= x1) & (yy >= y0) & (yy <= y1)
    return np.where(within, inside, -outside)


def _bilinear(premul: np.ndarray, xs: np.ndarray, ys: np.ndarray
              ) -> np.ndarray:
    """Bilinear sample of a premultiplied image; edges repeat."""
    h, w = premul.shape[:2]
    fx, fy = xs - 0.5, ys - 0.5
    x0 = np.floor(fx).astype(np.int64)
    y0 = np.floor(fy).astype(np.int64)
    tx = np.clip(fx - x0, 0.0, 1.0)
    ty = np.clip(fy - y0, 0.0, 1.0)
    x0c = np.clip(x0, 0, w - 1)
    x1c = np.clip(x0 + 1, 0, w - 1)
    y0c = np.clip(y0, 0, h - 1)
    y1c = np.clip(y0 + 1, 0, h - 1)
    p00 = premul[y0c, x0c]
    p10 = premul[y0c, x1c]
    p01 = premul[y1c, x0c]
    p11 = premul[y1c, x1c]
    top = p00 + (p10 - p00) * tx[..., None]
    bottom = p01 + (p11 - p01) * tx[..., None]
    return top + (bottom - top) * ty[..., None]


# -- the effects ------------------------------------------------------------


def _linear_color_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.linearcolor — distance from a key colour in RGB / hue / chroma."""
    v = check_params(params, PARAM_SPECS["linear_color_key"])
    key = np.array(v["key_color"], dtype=np.float64)
    premul = _load(img)
    c, _a0 = _straight(premul)
    mode = v["match_colors"]
    if mode == 1:
        d = _hue_dist(c, key)
    elif mode == 2:
        kc = _chroma(key)
        pc = _chroma(c)
        d = np.sqrt((pc[..., 0] - kc[0]) ** 2 + (pc[..., 1] - kc[1]) ** 2) / math.sqrt(2.0)
    else:
        d = np.sqrt(((c - key) ** 2).sum(axis=2)) / math.sqrt(3.0)
    tol, soft = v["tolerance"] / 100.0, v["softness"] / 100.0
    matte = np.clip((d - tol) / soft, 0.0, 1.0) if soft > 1e-6 else np.where(d > tol, 1.0, 0.0)
    if v["key_operation"] == 1:
        matte = 1.0 - matte
    return _save_rgba(_apply_matte_view(premul, matte, v["view"]))


def _color_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.colorkey — max channel difference, then thin/feather."""
    v = check_params(params, PARAM_SPECS["color_key"])
    key = np.array(v["key_color"], dtype=np.float64)
    premul = _load(img)
    c, _a0 = _straight(premul)
    d = np.max(np.abs(c - key), axis=2)
    matte = np.where(d <= v["color_tolerance"] / 255.0, 0.0, 1.0)
    matte = _thin_feather(matte, v["edge_thin"], v["edge_feather"])
    return _save_rgba(_apply_matte_view(premul, matte, 0))


def _luma_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.luma — a hard step on Rec.601 luma, then thin/feather."""
    v = check_params(params, PARAM_SPECS["luma_key"])
    premul = _load(img)
    c, _a0 = _straight(premul)
    lum = _luma_601(c) * 255.0
    thr, tol = v["threshold"], v["tolerance"]
    kind = v["key_type"]
    if kind == 0:
        keep = lum <= thr
    elif kind == 1:
        keep = lum >= thr
    elif kind == 2:
        keep = np.abs(lum - thr) > tol
    else:
        keep = np.abs(lum - thr) <= tol
    matte = np.where(keep, 1.0, 0.0)
    matte = _thin_feather(matte, v["edge_thin"], v["edge_feather"])
    return _save_rgba(_apply_matte_view(premul, matte, 0))


def _color_difference_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.colordifference — two partial mattes off the key's primary."""
    v = check_params(params, PARAM_SPECS["color_difference_key"])
    view = v["view"]
    if view == 0:
        return img
    key = np.array(v["key_color"], dtype=np.float64)
    premul = _load(img)
    c, a0 = _straight(premul)
    if v["color_matching_accuracy"] == 1:
        key = _srgb_to_linear(key)
        c = _srgb_to_linear(c)
    pi, o1, o2 = _primary_indices(key)
    kd1 = max(float(key[pi] - key[o1]), 1e-3)
    kd2 = max(float(key[pi] - key[o2]), 1e-3)
    ua = 1.0 - np.clip((c[..., pi] - c[..., o1]) / kd1, 0.0, 1.0)
    ub = 1.0 - np.clip((c[..., pi] - c[..., o2]) / kd2, 0.0, 1.0)
    ca = _matte_levels(ua, v["partial_a_in_black"], v["partial_a_in_white"],
                       v["partial_a_gamma"], v["partial_a_out_black"],
                       v["partial_a_out_white"])
    cb = _matte_levels(ub, v["partial_b_in_black"], v["partial_b_in_white"],
                       v["partial_b_gamma"], v["partial_b_out_black"],
                       v["partial_b_out_white"])
    um = np.maximum(ua, ub)
    cm = _matte_levels(np.maximum(ca, cb), v["black_level"],
                       v["white_level"], v["gamma"], 0.0, 255.0)

    def grey(m: np.ndarray) -> np.ndarray:
        out = np.zeros_like(premul)
        g = m * a0
        out[..., 0] = g
        out[..., 1] = g
        out[..., 2] = g
        out[..., 3] = 1.0
        return out

    h, w = premul.shape[:2]
    if view == 8:
        out = premul * cm[..., None]
        ys = np.arange(h)[:, None]
        xs = np.arange(w)[None, :]
        top = ys * 2 < h
        left = xs * 2 < w
        gca, gcb, gcm = grey(ca), grey(cb), grey(cm)
        out[top & left] = gca[top & left]
        out[top & ~left] = gcb[top & ~left]
        out[~top & left] = gcm[~top & left]
        return _save_rgba(out)
    if view == 1:
        return _save_rgba(grey(ua))
    if view == 2:
        return _save_rgba(grey(ca))
    if view == 3:
        return _save_rgba(grey(ub))
    if view == 4:
        return _save_rgba(grey(cb))
    if view == 5:
        return _save_rgba(grey(um))
    if view == 6:
        return _save_rgba(grey(cm))
    return _save_rgba(premul * cm[..., None])


def _color_range_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.colorrange — key by a range in Lab / YUV / RGB components."""
    v = check_params(params, PARAM_SPECS["color_range_key"])
    premul = _load(img)
    c, _a0 = _straight(premul)
    space = v["color_space"]
    if space == 0:
        lin = _srgb_to_linear(c)
        xyz = np.stack([
            lin[..., 0] * 0.4124 + lin[..., 1] * 0.3576 + lin[..., 2] * 0.1805,
            lin[..., 0] * 0.2126 + lin[..., 1] * 0.7152 + lin[..., 2] * 0.0722,
            lin[..., 0] * 0.0193 + lin[..., 1] * 0.1192 + lin[..., 2] * 0.9505,
        ], axis=-1)
        xn, yn, zn = 0.95047, 1.0, 1.08883
        def f(t):
            return np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16.0 / 116.0)
        fx, fy, fz = f(xyz[..., 0] / xn), f(xyz[..., 1] / yn), f(xyz[..., 2] / zn)
        comps = np.stack([116.0 * fy - 16.0, 500.0 * (fx - fy),
                          200.0 * (fy - fz)], axis=-1)
        comps[..., 0] *= 2.55
        comps[..., 1] += 128.0
        comps[..., 2] += 128.0
    elif space == 1:
        r, g, b = c[..., 0], c[..., 1], c[..., 2]
        comps = np.stack([
            (0.299 * r + 0.587 * g + 0.114 * b) * 255.0,
            (-0.14713 * r - 0.28886 * g + 0.436 * b) * 255.0 + 128.0,
            (0.615 * r - 0.51499 * g - 0.10001 * b) * 255.0 + 128.0,
        ], axis=-1)
    else:
        comps = c * 255.0
    lo = np.array([v["min_l"], v["min_a"], v["min_b"]])
    hi = np.array([v["max_l"], v["max_a"], v["max_b"]])
    out = np.maximum(np.maximum(lo - comps, comps - hi), 0.0).max(axis=2)
    fuzz = v["fuzziness"]
    matte = np.clip(out / fuzz, 0.0, 1.0) if fuzz > 0 else np.where(out > 0, 1.0, 0.0)
    return _save_rgba(_apply_matte_view(premul, matte, 0))


def _extract_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.extract — key on one channel's black/white points."""
    v = check_params(params, PARAM_SPECS["extract_key"])
    premul = _load(img)
    c, a0 = _straight(premul)
    channel = v["channel"]
    if channel == 0:
        vals = _luma_601(c)
    elif channel == 4:
        vals = a0
    else:
        vals = c[..., channel - 1]
    vals = vals * 255.0
    bp, wp = v["black_point"], v["white_point"]
    bs, ws = v["black_softness"], v["white_softness"]
    k = np.ones_like(vals)
    below = vals < bp
    above = vals > wp
    # Plain if/else on the scalar softness: np.where evaluates both
    # branches, so the guarded division still divides by zero (and
    # warns) when the softness is 0.
    if bs > 0:
        k[below] = np.clip(1.0 - (bp - vals[below]) / bs, 0.0, 1.0)
    else:
        k[below] = 0.0
    if ws > 0:
        k[above] = np.clip(1.0 - (vals[above] - wp) / ws, 0.0, 1.0)
    else:
        k[above] = 0.0
    if v["invert"]:
        k = 1.0 - k
    return _save_rgba(_apply_matte_view(premul, k, 0))


def _screen_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.screen — primary-channel screen key with despill."""
    v = check_params(params, PARAM_SPECS["screen_key"])
    view = v["view"]
    if view == 3:
        return img
    screen = np.array(v["screen_color"], dtype=np.float64)
    pi, o1, o2 = _primary_indices(screen)
    bal = v["screen_balance"] / 100.0
    sd = max(float(screen[pi] - _secondary(screen, o1, o2, bal)), 1e-3)
    gain = v["screen_gain"] / 100.0
    despill = v["despill"] / 100.0
    cb, cw = v["clip_black"] / 100.0, v["clip_white"] / 100.0
    premul = _load(img)
    key_src = premul
    if v["screen_preblur"] > 0:
        key_src = _gauss_image(premul, v["screen_preblur"] * 0.5,
                               v["screen_preblur"] * 0.5)
    c, _ = _straight(key_src)
    d = _gather(c, pi) - _secondary(c, o1, o2, bal)
    t = np.clip(d / sd * gain, 0.0, 1.0)
    k = np.clip((1.0 - t - cb) / max(cw - cb, 1e-3), 0.0, 1.0)
    sg = v["screen_shrink_grow"]
    if sg < 0:
        k = _morph_frac(k, -sg, False)
    elif sg > 0:
        k = _morph_frac(k, sg, True)
    if v["screen_softness"] > 0:
        k = _gauss_plane(k, v["screen_softness"] * 0.5,
                         v["screen_softness"] * 0.5)
    c0, a0 = _straight(premul)
    alpha = a0 * k
    if view == 1:
        out = np.zeros_like(premul)
        out[..., 0] = alpha
        out[..., 1] = alpha
        out[..., 2] = alpha
        out[..., 3] = 1.0
        return _save_rgba(out)
    if view == 2:
        status = np.where(alpha < 1e-3, 0.0,
                          np.where(alpha < 0.999, 0.5, 1.0))
        out = np.zeros_like(premul)
        out[..., 0] = status
        out[..., 1] = status
        out[..., 2] = status
        out[..., 3] = 1.0
        return _save_rgba(out)
    if v["edge_color"] == 1 or (k <= 1e-4).all():
        fg = c0
    else:
        fg = np.where((k <= 1e-4)[..., None], c0,
                      np.minimum(
                          np.maximum(c0 - (1.0 - k)[..., None] * screen, 0.0)
                          / np.where(k > 1e-4, k, 1.0)[..., None],
                          np.maximum(c0, 1.0)))
    spill = np.maximum(_gather(fg, pi) - _secondary(fg, o1, o2, bal), 0.0)
    fg = fg.copy()
    fg[..., pi] -= spill * despill
    return _save_rgba(_premul(fg, alpha))


def _spill_suppressor(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.spill — pull the key colour's excess out of the image."""
    v = check_params(params, PARAM_SPECS["spill_suppressor"])
    key = np.array(v["color_to_suppress"], dtype=np.float64)
    amt = v["suppression"] / 100.0
    premul = _load(img)
    c, a0 = _straight(premul)
    if v["color_accuracy"] == 1:
        kg = float(key.mean())
        kc = key - kg
        kn = float(np.linalg.norm(kc))
        if kn < 1e-5:
            return img
        direction = kc / kn
        g = c.mean(axis=2, keepdims=True)
        proj = ((c - g) * direction).sum(axis=2)
        c = np.where((proj > 0)[..., None],
                     c - (proj * amt)[..., None] * direction, c)
    else:
        pi, o1, o2 = _primary_indices(key)
        spill = np.maximum(_gather(c, pi)
                           - np.maximum(_gather(c, o1), _gather(c, o2)), 0.0)
        c = c.copy()
        c[..., pi] -= spill * amt
    return _save_rgba(_premul(c, a0))


_LUMA_W = np.array([0.2126, 0.7152, 0.0722])


def _advanced_spill_suppressor(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.advancedspill — dominant-colour spill with hue gate (Ultra)."""
    v = check_params(params, PARAM_SPECS["advanced_spill_suppressor"])
    ultra = v["method"] == 1
    premul = _load(img)
    c, a0 = _straight(premul)
    if ultra:
        pi, _, _ = _primary_indices(
            np.array(v["ultra_key_color"], dtype=np.float64))
    else:
        excess = np.zeros(3)
        for i in range(3):
            others = [j for j in range(3) if j != i]
            over = np.maximum(c[..., i] - np.maximum(c[..., others[0]],
                                                     c[..., others[1]]), 0.0)
            excess[i] = float((over * a0).sum())
        pi = int(np.argmax(excess))  # green-first tie-break via argmax order
        if excess[1] == excess[0] and excess[1] >= excess[2]:
            pi = 1
    o1, o2 = (1, 2) if pi == 0 else ((0, 2) if pi == 1 else (0, 1))
    amt = v["suppression"] / 100.0
    rng = v["ultra_spill_range"] / 100.0
    luma = v["ultra_luma_correction"] / 100.0
    tol = v["ultra_tolerance"] / 100.0 if ultra else 1.0
    desat = v["ultra_desaturate"] / 100.0 if ultra else 0.0
    neutral = v["ultra_spill_color_correction"] / 100.0 if ultra else 0.0
    if tol < 1.0:
        key_hue = _rgb_to_hsl(
            np.array(v["ultra_key_color"], dtype=np.float64))[0]
        hue = _rgb_to_hsl(c)[..., 0]
        hd = np.minimum(np.abs(hue - key_hue), 1.0 - np.abs(hue - key_hue))
        w = np.clip(1.0 - hd / (tol * 0.5), 0.0, 1.0)
    else:
        w = np.ones(c.shape[:2])
    mx = np.maximum(c[..., o1], c[..., o2])
    avg = (c[..., o1] + c[..., o2]) / 2.0
    limit = mx + (avg - mx) * rng
    spill = np.maximum(c[..., pi] - limit, 0.0) * amt * w
    c = c.copy()
    c[..., pi] -= spill
    back = spill * _LUMA_W[pi] * luma + spill * neutral / 3.0
    c += back[..., None]
    if desat > 0:
        lum = _luminance(c)
        kk = np.minimum(desat * np.minimum(spill * 4.0, 1.0), 1.0)
        c += (lum - c) * kk[..., None]
    return _save_rgba(_premul(c, a0))


def _key_cleaner(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.keycleaner — edge clean-up on a keyed plate."""
    v = check_params(params, PARAM_SPECS["key_cleaner"])
    r = max(v["additional_edge_radius"], 0.0)
    contrast = v["alpha_contrast"] / 100.0
    strength = v["strength"] / 100.0
    premul = _load(img)
    a_plane = premul[..., 3].copy()
    if v["reduce_chatter"]:
        a_plane = _gauss_plane(a_plane, 1.0, 1.0)
        a_plane = np.clip((a_plane - 0.5) * 1.5 + 0.5, 0.0, 1.0)
    est = None
    if r > 0 and strength > 0:
        est = _gauss_image(premul, r * 0.5, r * 0.5)
    c, a0 = _straight(premul)
    if est is not None:
        ec, ea = _straight(est)
        mask = (a0 > 1e-4) & (a0 < 0.999) & (ea > 1e-4)
        t = strength * (1.0 - a0)
        c = np.where(mask[..., None], c + (ec - c) * t[..., None], c)
    na = np.clip((a_plane - 0.5) * contrast + 0.5, 0.0, 1.0)
    na = np.where(a0 <= 1e-6, 0.0, na)
    return _save_rgba(_premul(c, na))


def _hsl_to_rgb_scalar(h: float, s: float, light: float) -> np.ndarray:
    if s == 0:
        return np.array([light, light, light])
    q = light * (1.0 + s) if light < 0.5 else light + s - light * s
    p = 2.0 * light - q

    def channel(t: float) -> float:
        t %= 1.0
        if t < 1.0 / 6.0:
            return p + (q - p) * 6.0 * t
        if t < 0.5:
            return q
        if t < 2.0 / 3.0:
            return p + (q - p) * (2.0 / 3.0 - t) * 6.0
        return p

    return np.array([channel(h + 1.0 / 3.0), channel(h), channel(h - 1.0 / 3.0)])


def _correct(c: np.ndarray, sat: float, contrast: float,
             bright: float) -> np.ndarray:
    """Upstream ``correct``: saturation about the luma, then
    contrast/brightness about the mid-point."""
    lum = _luminance(c)
    c = lum[..., None] + (c - lum[..., None]) * sat
    return ((c - 0.5) * contrast + 0.5) * bright


def _suppress(c: np.ndarray, kind: int, bal: float, amt: float) -> np.ndarray:
    """Upstream ``suppress``: pull an excess primary (1..3) or a
    secondary's two channels (4..6) down toward the other channels."""
    if kind == 0 or amt <= 0:
        return c
    c = c.copy()
    if kind <= 3:
        k = kind - 1
        a, b = (k + 1) % 3, (k + 2) % 3
        limit = c[..., a] * bal + c[..., b] * (1.0 - bal)
        c[..., k] -= np.maximum(c[..., k] - limit, 0.0) * amt
    else:
        third = kind - 4
        a, b = (third + 1) % 3, (third + 2) % 3
        excess = np.maximum(np.minimum(c[..., a], c[..., b])
                            - c[..., third], 0.0) * amt
        c[..., a] -= excess
        c[..., b] -= excess
    return c


def _balance(hue_deg: float, sat_pct: float) -> np.ndarray:
    """Upstream ``balance``: a hue-wheel tint, scaled by saturation."""
    s = sat_pct / 100.0
    if s <= 0:
        return np.zeros(3)
    rgb = _hsl_to_rgb_scalar((hue_deg / 360.0) % 1.0, 1.0, 0.5)
    lum = _luminance(rgb)
    return (rgb - lum) * s * 0.5


def _colour_balance(c: np.ndarray, tint: np.ndarray) -> np.ndarray:
    if np.all(tint == 0):
        return c
    return np.maximum(c + tint, 0.0)


def _apply_replace(fg: np.ndarray, method: int, rc: np.ndarray,
                   amt: np.ndarray, src_c: np.ndarray) -> np.ndarray:
    """Upstream ``apply_replace``: blend the foreground toward the
    source (1), replace it with a colour (2), or replace it with a
    luminance-scaled colour (3), by ``amt``."""
    if method == 0 or not np.any(amt > 0):
        return fg
    if method == 1:
        return fg + (src_c - fg) * amt[..., None]
    if method == 2:
        return np.where((amt > 0)[..., None], rc, fg)
    lum = _luminance(src_c) / max(float(_luminance(rc)), 1e-4)
    return fg + (rc * lum[..., None] - fg) * amt[..., None]


def _nearest(premul: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Nearest sample (floor, edges repeat) — the crop source's ``get``."""
    h, w = premul.shape[:2]
    xi = np.clip(np.floor(xs).astype(np.int64), 0, w - 1)
    yi = np.clip(np.floor(ys).astype(np.int64), 0, h - 1)
    return premul[yi, xi]


def _crop_source(img: Image.Image, v: dict) -> np.ndarray:
    """Upstream ``crop_source``: crop the borders, filling the cut
    with the edge colour or a folded repeat/reflect/wrap of the edge."""
    premul = _load(img)
    crops = [v["crop_left"] / 100.0, v["crop_right"] / 100.0,
             v["crop_top"] / 100.0, v["crop_bottom"] / 100.0]
    if all(c <= 0 for c in crops):
        return premul
    xm, ym = v["crop_x_method"], v["crop_y_method"]
    ea = v["edge_colour_alpha"] / 100.0
    if xm == 0 and ym == 0 and ea <= 0:
        # Borders are cut by the ``cropped`` flag in the pixel loop.
        return premul
    h, w = premul.shape[:2]
    x0, x1 = crops[0] * w, (1.0 - crops[1]) * w
    y0, y1 = crops[2] * h, (1.0 - crops[3]) * h

    def fold(f: np.ndarray, lo: float, hi: float, method: int) -> np.ndarray:
        span = hi - lo
        if method == 0:
            return np.where((f >= lo) & (f < hi), f, np.nan)
        if method == 1:
            return np.clip(f, lo, hi - 0.5)
        if method == 2:
            m = np.mod(f - lo, 2.0 * span)
            return np.where(m > span, lo + 2.0 * span - m, lo + m)
        return lo + np.mod(f - lo, span)

    xs = np.arange(w, dtype=np.float64) + 0.5
    ys = np.arange(h, dtype=np.float64) + 0.5
    fx = fold(xs[None, :], x0, x1, xm)
    fy = fold(ys[:, None], y0, y1, ym)
    valid = (~np.isnan(fx)) & (~np.isnan(fy))
    sx = np.where(np.isnan(fx), 0.0, fx)
    sy = np.where(np.isnan(fy), 0.0, fy)
    sampled = _nearest(premul, np.broadcast_to(sx, (h, w)),
                       np.broadcast_to(sy, (h, w)))
    ec = np.array(v["edge_colour"], dtype=np.float64)
    edge = np.zeros(premul.shape)
    edge[..., :3] = ec * ea
    edge[..., 3] = ea
    return np.where(valid[..., None], sampled, edge)


def _keylight(img: Image.Image, params: dict) -> Image.Image:
    """ec.keying.keylight — Keylight 1.2: screen matte, despill,
    colour correction and edge work. Inside/outside masks are not
    part of Devon's still-image registry, so they default to none —
    exactly as the Rust code behaves with no mask layer selected."""
    v = check_params(params, PARAM_SPECS["keylight"])
    view = v["view"]
    if view == 0:
        return img
    screen = np.array(v["screen_color"], dtype=np.float64)
    pi, o1, o2 = _primary_sorted_indices(screen)
    gain = v["screen_gain"] / 100.0
    bal = v["screen_balance"] / 100.0
    dbias = np.array(v["despill_bias"], dtype=np.float64)
    abias = dbias if v["lock_biases_together"] else np.array(
        v["alpha_bias"], dtype=np.float64)
    s_alpha = _neutralise(screen, abias)
    sd = max(float(_screen_diff(s_alpha, pi, o1, o2, bal)), 1e-3)
    cb = v["screen_matte_clip_black"] / 100.0
    cw = v["screen_matte_clip_white"] / 100.0
    src = _crop_source(img, v)
    key_src = src
    if v["screen_preblur"] > 0:
        key_src = _gauss_image(src, v["screen_preblur"] * 0.5,
                               v["screen_preblur"] * 0.5)
    c, _ = _straight(key_src)
    d = _screen_diff(_neutralise(c, abias), pi, o1, o2, bal)
    raw = np.clip(1.0 - gain * d / sd, 0.0, 1.0)

    def clip(x: np.ndarray) -> np.ndarray:
        return np.clip((x - cb) / max(cw - cb, 1e-4), 0.0, 1.0)

    m = clip(raw)
    rollback = v["clip_rollback"]
    if rollback > 0:
        grown = _morph_frac(m, rollback, True)
        shrunk = _morph_frac(m, rollback, False)
        m = np.where(grown > shrunk + 1e-4,
                     np.minimum(np.maximum(m, raw), grown), m)
    if v["despot_black"] > 0:
        m = _morph_frac(_morph_frac(m, v["despot_black"], True),
                        v["despot_black"], False)
    if v["despot_white"] > 0:
        m = _morph_frac(_morph_frac(m, v["despot_white"], False),
                        v["despot_white"], True)
    sg = v["screen_matte_shrink_grow"]
    if sg < 0:
        m = _morph_frac(m, -sg, False)
    elif sg > 0:
        m = _morph_frac(m, sg, True)
    if v["screen_matte_softness"] > 0:
        m = _gauss_plane(m, v["screen_matte_softness"] * 0.5,
                         v["screen_matte_softness"] * 0.5)
    sm = m
    sa = np.clip(src[..., 3], 0.0, 1.0)
    combined = sm
    if v["source_alpha"] == 1:
        combined = np.maximum(combined, sa)
    elif v["source_alpha"] == 2:
        combined = combined * sa
    edge = np.zeros_like(sm)
    if v["edge_enable_correction"]:
        partial = ((combined > 1e-4) & (combined < 0.9999)).astype(np.float64)
        band = _morph_frac(partial, v["edge_grow"], True)
        if v["edge_softness"] > 0:
            band = _gauss_plane(band, v["edge_softness"] * 0.5,
                                v["edge_softness"] * 0.5)
        edge = np.minimum(band * (1.0 + v["edge_hardness"] / 100.0 * 4.0), 1.0)
    c_src, _ = _straight(src)
    h, w = src.shape[:2]
    lx = ((np.arange(w, dtype=np.float64) + 0.5) / w)[None, :]
    ly = ((np.arange(h, dtype=np.float64) + 0.5) / h)[:, None]
    cropped = ((lx < v["crop_left"] / 100.0)
               | (lx > 1.0 - v["crop_right"] / 100.0)
               | (ly < v["crop_top"] / 100.0)
               | (ly > 1.0 - v["crop_bottom"] / 100.0)) \
        & (v["edge_colour_alpha"] <= 0) \
        & (v["crop_x_method"] == 0) & (v["crop_y_method"] == 0)
    ar = np.maximum(raw, 1e-4)
    fg = np.clip((c_src - (1.0 - ar)[..., None] * screen) / ar[..., None],
                 0.0, None)
    nfg = _neutralise(fg, dbias)
    spill = np.maximum(_screen_diff(nfg, pi, o1, o2, bal), 0.0)
    l0 = max(float(_luminance(dbias) / max(float(dbias[pi]), 1e-4)), 1e-4)
    fg = fg.copy()
    fg[..., pi] -= spill / l0
    intermediate = fg
    raised = np.maximum(sm - raw, 0.0)
    fg = _apply_replace(fg, v["replace_method"],
                        np.array(v["replace_colour"], dtype=np.float64),
                        raised, c_src)
    # Inside-replace amount is zero with no inside mask: a no-op.
    fg_cc = v["fg_enable_correction"]
    if fg_cc:
        fg = _colour_balance(
            _suppress(_correct(fg, v["fg_saturation"] / 100.0,
                               v["fg_contrast"] / 100.0 + 1.0,
                               v["fg_brightness"] / 100.0 + 1.0),
                      v["fg_colour_suppression"],
                      v["fg_suppression_balance"] / 100.0,
                      v["fg_suppression_amount"] / 100.0),
            _balance(v["fg_colour_balance_hue"],
                     v["fg_colour_balance_saturation"]))
    if v["edge_enable_correction"]:
        ce = _colour_balance(
            _suppress(_correct(fg, v["edge_saturation"] / 100.0,
                               v["edge_contrast"] / 100.0 + 1.0,
                               v["edge_brightness"] / 100.0 + 1.0),
                      v["edge_colour_suppression"],
                      v["edge_suppression_balance"] / 100.0,
                      v["edge_suppression_amount"] / 100.0),
            _balance(v["edge_colour_balance_hue"],
                     v["edge_colour_balance_saturation"]))
        fg = fg + (ce - fg) * edge[..., None]

    def grey(plane: np.ndarray) -> np.ndarray:
        out = np.zeros_like(src)
        out[..., 0] = plane
        out[..., 1] = plane
        out[..., 2] = plane
        out[..., 3] = 1.0
        return out

    if view == 1:
        return _save_rgba(grey(sa))
    if view == 2:
        cs = _neutralise(c_src, dbias)
        s2 = np.maximum(_screen_diff(cs, pi, o1, o2, bal), 0.0)
        cs = cs.copy()
        cs[..., pi] -= s2
        if fg_cc:
            cs = _correct(cs, v["fg_saturation"] / 100.0,
                          v["fg_contrast"] / 100.0 + 1.0,
                          v["fg_brightness"] / 100.0 + 1.0)
        out = np.zeros_like(src)
        out[..., :3] = cs
        out[..., 3] = 1.0
        return _save_rgba(out)
    if view == 3:
        return _save_rgba(grey(edge))
    if view == 4:
        return _save_rgba(grey(sm))
    if view == 5 or view == 6:
        return _save_rgba(grey(np.zeros_like(sm)))
    if view == 7:
        return _save_rgba(grey(combined))
    if view == 8:
        status = np.where(combined < 1e-3, 0.0,
                          np.where(combined < 0.999, 0.5, 1.0))
        return _save_rgba(grey(status))
    if view == 9:
        return _save_rgba(_premul(intermediate, sm))
    if v["unpremultiply_result"]:
        out = _premul(fg, combined)
    else:
        out = _premul(fg * combined[..., None], combined)
    out = np.where(cropped[..., None], 0.0, out)
    return _save_rgba(out)


def _difference_matte(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.differencematte — key by difference from a plate image.

    The upstream difference layer is a layer reference; Devon takes
    a ``plate`` file path instead. With no plate the image passes
    through (the Rust difference-against-self is a host-model
    artifact, not a behaviour worth copying)."""
    v = check_params(params, PARAM_SPECS["difference_matte"])
    view = v["view"]
    if view == 1:
        return img
    if not v["plate"]:
        return img
    try:
        plate_pil = Image.open(v["plate"]).convert("RGBA")
    except (OSError, ValueError):
        return img
    if plate_pil.size != img.size:
        if v["if_layer_sizes_differ"] == 1:
            plate_pil = plate_pil.resize(img.size, Image.BICUBIC)
        else:
            pw, ph = plate_pil.size
            w, h = img.size
            if pw >= w and ph >= h:
                left, top = (pw - w) // 2, (ph - h) // 2
                plate_pil = plate_pil.crop((left, top, left + w, top + h))
            else:
                canvas = Image.new("RGBA", img.size, (0, 0, 0, 0))
                canvas.paste(plate_pil, ((w - pw) // 2, (h - ph) // 2))
                plate_pil = canvas
    premul = _load(img)
    plate = _load(plate_pil)
    blur = v["blur_before_difference"]
    if blur > 0.05:
        premul = _gauss_image(premul, blur * 0.5, blur * 0.5)
        plate = _gauss_image(plate, blur * 0.5, blur * 0.5)
    c, a0 = _straight(premul)
    oc, oa = _straight(plate)
    d = np.maximum(np.max(np.abs(c - oc), axis=2), np.abs(a0 - oa))
    tol = v["matching_tolerance"] / 100.0
    soft = v["matching_softness"] / 100.0
    # Plain if/else on the scalar softness: np.where evaluates both
    # branches, so the guarded division still divides by zero (and
    # warns) when the softness is 0.
    if soft <= 1e-6:
        m = np.where(d <= tol, 0.0, 1.0)
    else:
        m = np.where(d <= tol, 0.0,
                     np.clip((d - tol) / soft, 0.0, 1.0))
    if view == 2:
        out = np.zeros_like(premul)
        g = m * premul[..., 3]
        out[..., 0] = g
        out[..., 1] = g
        out[..., 2] = g
        out[..., 3] = premul[..., 3]
        return _save_rgba(out)
    return _save_rgba(premul * m[..., None])


def _inner_outer_key(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.innerouter — key from foreground/background rects.

    The upstream masks are layers; Devon takes rects (0..1
    fractions) instead, and the cleanup brush strokes have no
    still-image path and are omitted. With no foreground rect the
    image passes through."""
    v = check_params(params, PARAM_SPECS["inner_outer_key"])
    premul = _load(img)
    h, w = premul.shape[:2]
    fg = _rect_plane(w, h, v["foreground"])
    bg = _rect_plane(w, h, v["background"])
    if not np.any(fg > 0.5):
        return img
    radius = v["single_mask_highlight_radius"]
    if np.any(bg > 0.5):
        tri = np.where(fg > 0.5, 1.0, np.where(bg > 0.5, 0.5, 0.0))
    elif radius > 0:
        sdf = _rect_sdf(w, h, v["foreground"])
        tri = np.where(sdf > radius, 1.0, np.where(sdf < -radius, 0.0, 0.5))
    else:
        tri = fg
    alpha = tri.copy()
    unknown = (tri > 0.25) & (tri < 0.75)
    c, a0 = _straight(premul)
    if np.any(unknown):
        sigma = max(radius, 4.0, min(w, h) * 0.02)
        known_f = tri > 0.75
        known_b = tri < 0.25

        def est(known: np.ndarray) -> np.ndarray:
            wsum = _gauss_plane(known.astype(np.float64), sigma, sigma)
            safe = np.where(wsum > 1e-6, wsum, 1.0)
            chans = [_gauss_plane((c[..., k] * known).astype(np.float64),
                                  sigma, sigma) for k in range(3)]
            return np.stack([np.where(wsum > 1e-6, ch / safe, 0.0)
                             for ch in chans], axis=-1)

        fc = est(known_f)
        bc = est(known_b)
        d = fc - bc
        dd = (d * d).sum(axis=2)
        proj = ((c - bc) * d).sum(axis=2)
        a_unk = np.where(dd < 1e-6, 0.5,
                         np.clip(proj / np.where(dd < 1e-6, 1.0, dd),
                                 0.0, 1.0))
        alpha = np.where(unknown, a_unk, alpha)
        decon = unknown & (alpha > 0.02)
        c = np.where(decon[..., None],
                     np.clip((c - (1.0 - alpha)[..., None] * bc)
                             / np.where(alpha > 0.02, alpha, 1.0)[..., None],
                             0.0, 1.0), c)
    thin = v["edge_thin"]
    if abs(thin) > 0.01:
        alpha = _morph_frac(alpha, abs(thin), thin < 0)
    if v["edge_feather"] > 0.05:
        alpha = _gauss_plane(alpha, v["edge_feather"] * 0.5,
                             v["edge_feather"] * 0.5)
    m = alpha
    if v["edge_threshold"] > 0:
        m = np.where(m < v["edge_threshold"] / 100.0, 0.0, m)
    if v["invert_extraction"]:
        m = 1.0 - m
    keyed = _premul(c, a0 * m)
    out = keyed + (premul - keyed) * (v["blend_with_original"] / 100.0)
    return _save_rgba(out)


def _unmult(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.unmult — remove a black or white background's matting."""
    v = check_params(params, PARAM_SPECS["unmult"])
    white = v["background_color"] == 1
    level = (v["white_level"] if white else v["black_level"]) / 100.0
    soft = v["softness"] / 100.0
    premul = _load(img)
    c, a0 = _straight(premul)
    if white:
        d = 1.0 - np.min(c, axis=2)
        start = 1.0 - level
    else:
        d = np.max(c, axis=2)
        start = level
    d = np.clip(d, 0.0, 1.0)
    width = soft * (1.0 - start)
    m = np.clip((d - start) / width, 0.0, 1.0) if width > 1e-6 else np.where(d > start, 1.0, 0.0)
    keep = m > 1e-6
    bg = 1.0 if white else 0.0
    o = c
    if v["remove_color_matting"]:
        o = (c - bg * (1.0 - m)[..., None]) \
            / np.where(keep, m, 1.0)[..., None]
    if v["clip_hdr_results"]:
        o = np.clip(o, 0.0, 1.0)
    out = _premul(np.where(keep[..., None], o, 0.0), a0 * m)
    return _save_rgba(out)


def _wire_removal(img: Image.Image, params: dict) -> Image.Image:
    """ec.key.ccsimplewireremoval — remove a wire by sampling across it.

    Frame Offset falls back to Displace when no neighbour frame
    exists — exactly as the Rust code does."""
    v = check_params(params, PARAM_SPECS["wire_removal"])
    half = max(v["thickness"] * 0.5, 0.0)
    if half <= 0:
        return img
    slope = min(max(v["slope"] / 100.0, 0.0), 1.0)
    mirror = min(max(v["mirror_blend"] / 100.0, 0.0), 1.0)
    ax, ay = v["point_a"]
    bx, by = v["point_b"]
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return img
    tx, ty = dx / length, dy / length
    nx, ny = -ty, tx
    soft_w = half * slope
    premul = _load(img)
    h, w = premul.shape[:2]
    xs = np.arange(w, dtype=np.float64) + 0.5
    ys = np.arange(h, dtype=np.float64) + 0.5
    xx, yy = np.meshgrid(xs, ys)
    qx, qy = xx - ax, yy - ay
    d = qx * nx + qy * ny
    ad = np.abs(d)
    along = qx * tx + qy * ty
    mask = (along >= 0) & (along <= length) & (ad <= half + soft_w)
    base_x = xx - d * nx
    base_y = yy - d * ny
    edge = half + 1.0
    style = v["removal_style"]
    if style == 0:
        t = np.clip((d + edge) / (2.0 * edge), 0.0, 1.0)
        s0 = _bilinear(premul, base_x - nx * edge, base_y - ny * edge)
        s1 = _bilinear(premul, base_x + nx * edge, base_y + ny * edge)
        repl = s0 + (s1 - s0) * t[..., None]
    elif style == 3:
        sx = np.where(abs(nx) > 1e-6, (half - ad + 1.0) / abs(nx), 0.0)
        direction = np.where(d * nx >= 0, 1.0, -1.0)
        sh = _bilinear(premul, xx + direction * sx, yy)
        if mirror > 0:
            mi = _bilinear(premul, xx - direction * sx, yy)
            repl = sh + (mi - sh) * (mirror * 0.5)
        else:
            repl = sh
    else:  # Displace, and Frame Offset with no neighbour frame.
        s = np.where(d >= 0, d + 2.0 * (half - ad) + 1.0,
                     d - 2.0 * (half - ad) - 1.0)
        sh = _bilinear(premul, base_x + nx * s, base_y + ny * s)
        if mirror > 0:
            mi = _bilinear(premul, base_x - nx * s, base_y - ny * s)
            repl = sh + (mi - sh) * (mirror * 0.5)
        else:
            repl = sh
    k = np.where(ad <= half, 1.0,
                 1.0 - _smoothstep(half, half + soft_w, ad))
    out = premul + (repl - premul) * (k * mask)[..., None]
    return _save_rgba(out)


EFFECTS = {
    "linear_color_key": _linear_color_key,
    "color_key": _color_key,
    "luma_key": _luma_key,
    "color_difference_key": _color_difference_key,
    "color_range_key": _color_range_key,
    "extract_key": _extract_key,
    "screen_key": _screen_key,
    "spill_suppressor": _spill_suppressor,
    "advanced_spill_suppressor": _advanced_spill_suppressor,
    "key_cleaner": _key_cleaner,
    "keylight": _keylight,
    "difference_matte": _difference_matte,
    "inner_outer_key": _inner_outer_key,
    "unmult": _unmult,
    "wire_removal": _wire_removal,
}
