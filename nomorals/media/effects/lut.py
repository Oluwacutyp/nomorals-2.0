"""LUT / OCIO family — a real port of EffectCraft's OCIO modules.

Upstream: ``crates/effects/src/ocio/`` — ``registry.rs`` (the seven
effects), ``effects.rs`` (colourspace, CDL, display, file, look,
profile converter, stabiliser), ``space.rs`` (the 12 built-in
spaces, Bradford adaptation, transfer functions), ``cdl.rs`` (ASC
CDL), ``lut.rs`` (``.cube`` / ``.3dl`` / ``.spi1d`` / ``.spi3d`` /
``.spimtx`` / ``.csp`` parsers and the lattice), ``utility.rs``
(the ``Lut`` struct: trilinear / tetrahedral / nearest). The
upstream ids are recorded in :data:`UPSTREAM_IDS`.

Honest adaptations, all documented where they occur:

* The custom ``.ocio`` YAML configuration is not ported (a
  1371-line parser of its own) — with Configuration ▸ Custom the
  pixels pass through, exactly as the Rust code behaves when the
  config can't be read (its host UI carries the warning).
* ``ocio_file`` gains a ``format`` parameter (default Auto) that
  routes the parser explicitly — needed because content detection
  cannot tell an inline ``.spimtx`` (twelve bare numbers) from a
  ``.3dl``.
* ``color_stabilizer`` takes a ``reference`` image file path
  instead of a frame number, and its mode parameter is called
  ``mode`` (Brightness / Levels / Curves).
* ``color_profile_converter`` takes ``source`` / ``destination``
  profile names; the project working space is sRGB (Devon has no
  per-project working space in the still-image path).
"""

from __future__ import annotations

import contextlib
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image

from ..caps import max_lut_1d, max_lut_lattice
from ._params import EffectError, boolean, check_params, enum, num, point, string
from .keying import _load, _premul, _save_rgba, _straight

__all__ = ["UPSTREAM_IDS", "EFFECTS", "PARAM_SPECS", "SPACE_NAMES",
           "DISPLAY_NAMES", "LOOK_NAMES", "PROFILE_NAMES"]

UPSTREAM_IDS = {
    "ocio_file": "ec.color.ociofile",
    "ocio_cdl": "ec.color.ociocdl",
    "ocio_colorspace": "ec.color.ociocolorspace",
    "ocio_display": "ec.color.ociodisplay",
    "ocio_look": "ec.color.ociolook",
    "color_stabilizer": "ec.color.colorstabilizer",
    "color_profile_converter": "ec.utility.colorprofileconverter",
}

# -- parameter specs --------------------------------------------------------

SPACE_NAMES = [
    "ACES2065-1", "ACEScg", "ACEScct", "Linear Rec.709 (sRGB)", "sRGB",
    "Gamma 2.4 Rec.709", "Linear Rec.2020", "Gamma 2.4 Rec.2020",
    "Linear P3-D65", "Display P3", "CIE-XYZ-D65", "Raw",
]
DISPLAY_NAMES = ["sRGB", "Rec.1886 Rec.709", "Display P3", "Rec.2100-PQ"]
VIEW_NAMES = ["Standard", "Tone Mapped", "Raw"]
LOOK_NAMES = ["None", "Warm", "Cool", "High Contrast", "Low Contrast",
              "Desaturated", "Vivid"]
PROFILE_NAMES = ["Project Working Space", "sRGB IEC61966-2.1",
                 "HDTV (Rec. 709)", "Rec. 2020", "Display P3", "ACEScg",
                 "ACES2065-1"]
_FORMAT_NAMES = ["Auto", "cube", "3dl", "spi1d", "spi3d", "spimtx", "csp", "cdl"]

PARAM_SPECS = {
    "ocio_file": {
        "file": string(""),
        "ccc_id": string(""),
        "interpolation": enum("Best", ["Nearest", "Linear", "Tetrahedral", "Best"]),
        "direction": enum("Forward", ["Forward", "Inverse"]),
        "format": enum("Auto", _FORMAT_NAMES),
    },
    "ocio_cdl": {
        "slope_red": num(1.0, 0.0, 100.0),
        "slope_green": num(1.0, 0.0, 100.0),
        "slope_blue": num(1.0, 0.0, 100.0),
        "offset_red": num(0.0, -100.0, 100.0),
        "offset_green": num(0.0, -100.0, 100.0),
        "offset_blue": num(0.0, -100.0, 100.0),
        "power_red": num(1.0, 0.0, 100.0),
        "power_green": num(1.0, 0.0, 100.0),
        "power_blue": num(1.0, 0.0, 100.0),
        "saturation": num(1.0, 0.0, 100.0),
        "style": enum("ASC CDL v1.2", ["ASC CDL v1.2", "No Clamp"]),
        "direction": enum("Forward", ["Forward", "Inverse"]),
    },
    "ocio_colorspace": {
        "config": enum("Built-in (EffectCraft minimal)",
                       ["Built-in (EffectCraft minimal)", "Custom (.ocio file)"]),
        "config_file": string(""),
        "source": enum("Linear Rec.709 (sRGB)", SPACE_NAMES),
        "source_name": string(""),
        "destination": enum("sRGB", SPACE_NAMES),
        "destination_name": string(""),
        "direction": enum("Forward", ["Forward", "Inverse"]),
    },
    "ocio_display": {
        "config": enum("Built-in (EffectCraft minimal)",
                       ["Built-in (EffectCraft minimal)", "Custom (.ocio file)"]),
        "config_file": string(""),
        "source": enum("Linear Rec.709 (sRGB)", SPACE_NAMES),
        "source_name": string(""),
        "display": enum("sRGB", DISPLAY_NAMES),
        "display_name": string(""),
        "view": enum("Standard", VIEW_NAMES),
        "view_name": string(""),
        "direction": enum("Forward", ["Forward", "Inverse"]),
    },
    "ocio_look": {
        "config": enum("Built-in (EffectCraft minimal)",
                       ["Built-in (EffectCraft minimal)"]),
        "source": enum("ACEScg", SPACE_NAMES),
        "source_name": string(""),
        "destination": enum("ACEScg", SPACE_NAMES),
        "destination_name": string(""),
        "look": enum("None", LOOK_NAMES),
        "looks": string(""),
        "direction": enum("Forward", ["Forward", "Inverse"]),
    },
    "color_stabilizer": {
        "reference": string(""),
        "mode": enum("Brightness", ["Brightness", "Levels", "Curves"]),
        "black_point": point([0.25, 0.75]),
        "mid_point": point([0.5, 0.5]),
        "white_point": point([0.75, 0.25]),
        "sample_size": num(5.0, 1.0, 100.0),
    },
    "color_profile_converter": {
        "source": enum("Project Working Space", PROFILE_NAMES),
        "destination": enum("sRGB IEC61966-2.1", PROFILE_NAMES),
        "intent": enum("Relative Colorimetric",
                       ["Perceptual", "Relative Colorimetric", "Saturation",
                        "Absolute Colorimetric"]),
        "linearize_input_profile": boolean(False),
        "linearize_output_profile": boolean(False),
        "use_black_point_compensation": boolean(True),
        "scene_ref_compensation": enum("Scene Referred (No Compensation)",
                                       ["Scene Referred (No Compensation)",
                                        "Display Referred",
                                        "Scene Referred"]),
    },
}


# -- transfer functions (space.rs) ------------------------------------------

_M1 = 2610.0 / 16384.0
_M2 = 2523.0 / 4096.0 * 128.0
_C1 = 3424.0 / 4096.0
_C2 = 2413.0 / 4096.0 * 32.0
_C3 = 2392.0 / 4096.0 * 32.0
_ACES_CCT_TOE = 0.155251141552511
_ACES_CCT_OFF = 0.0729055341958355
_ACES_CCT_SLOPE = 10.5402377416545


def _tf_decode(tf: str, v: np.ndarray) -> np.ndarray:
    if tf == "linear":
        return v
    if tf == "srgb":
        a = np.abs(v)
        out = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
        return np.sign(v) * out
    if tf.startswith("gamma"):
        g = float(tf[5:])
        return np.sign(v) * np.abs(v) ** g
    if tf == "acescct":
        return np.where(
            v <= _ACES_CCT_TOE, (v - _ACES_CCT_OFF) / _ACES_CCT_SLOPE,
            np.where(v < (math.log2(65504.0) + 9.72) / 17.52,
                     2.0 ** (v * 17.52 - 9.72), 65504.0))
    if tf == "pq":
        e = np.maximum(v, 0.0) ** (1.0 / _M2)
        return ((np.maximum(e - _C1, 0.0)
                 / np.maximum(_C2 - _C3 * e, 1e-12)) ** (1.0 / _M1)) * 100.0
    raise EffectError(f"unknown transfer function {tf!r}")


def _tf_encode(tf: str, v: np.ndarray) -> np.ndarray:
    if tf == "linear":
        return v
    if tf == "srgb":
        a = np.abs(v)
        out = np.where(a <= 0.0031308, a * 12.92,
                       1.055 * a ** (1.0 / 2.4) - 0.055)
        return np.sign(v) * out
    if tf.startswith("gamma"):
        g = float(tf[5:])
        return np.sign(v) * np.abs(v) ** (1.0 / g)
    if tf == "acescct":
        return np.where(v <= 0.0078125,
                        _ACES_CCT_SLOPE * v + _ACES_CCT_OFF,
                        (np.log2(np.maximum(v, 1e-12)) + 9.72) / 17.52)
    if tf == "pq":
        y = (np.maximum(v / 100.0, 0.0)) ** _M1
        return ((_C1 + _C2 * y) / (1.0 + _C3 * y)) ** _M2
    raise EffectError(f"unknown transfer function {tf!r}")


# -- colour spaces (space.rs) ------------------------------------------------

_D65 = np.array([0.3127, 0.3290])
_ACES_WHITE = np.array([0.32168, 0.33767])
_PRIMARIES = {
    "REC709": np.array([[0.640, 0.330], [0.300, 0.600], [0.150, 0.060]]),
    "REC2020": np.array([[0.708, 0.292], [0.170, 0.797], [0.131, 0.046]]),
    "P3": np.array([[0.680, 0.320], [0.265, 0.690], [0.150, 0.060]]),
    "AP0": np.array([[0.7347, 0.2653], [0.0, 1.0], [0.0001, -0.0770]]),
    "AP1": np.array([[0.713, 0.293], [0.165, 0.830], [0.128, 0.044]]),
}
_MB = np.array([[0.8951, 0.2664, -0.1614],
                [-0.7502, 1.7135, 0.0367],
                [0.0389, -0.0685, 1.0296]])
_IDENTITY = np.eye(3)


def _xyz_chroma(c: np.ndarray) -> np.ndarray:
    return np.array([c[0] / c[1], 1.0, (1.0 - c[0] - c[1]) / c[1]])


def _bradford(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    if np.array_equal(src, dst):
        return _IDENTITY.copy()
    s = _MB @ _xyz_chroma(src)
    d = _MB @ _xyz_chroma(dst)
    diag = np.diag(d / s)
    return np.linalg.inv(_MB) @ diag @ _MB


def _rgb_to_xyz_matrix(prims: np.ndarray, white: np.ndarray) -> np.ndarray:
    m = np.column_stack([_xyz_chroma(prims[0]), _xyz_chroma(prims[1]),
                         _xyz_chroma(prims[2])])
    s = np.linalg.solve(m, _xyz_chroma(white))
    return m * s


class _Space:
    """One built-in colour space: primaries, white, transfer, raw flag."""

    def __init__(self, name: str, prims: str | None, white: np.ndarray,
                 tf: str, raw: bool = False):
        self.name = name
        self.prims = prims
        self.white = white
        self.tf = tf
        self.raw = raw

    def to_ref(self, adapt: bool) -> np.ndarray:
        if self.prims is None:
            return _IDENTITY.copy()
        m = _rgb_to_xyz_matrix(_PRIMARIES[self.prims], self.white)
        if adapt:
            return _bradford(self.white, _D65) @ m
        return m


_SPACES = [
    _Space("ACES2065-1", "AP0", _ACES_WHITE, "linear"),
    _Space("ACEScg", "AP1", _ACES_WHITE, "linear"),
    _Space("ACEScct", "AP1", _ACES_WHITE, "acescct"),
    _Space("Linear Rec.709 (sRGB)", "REC709", _D65, "linear"),
    _Space("sRGB", "REC709", _D65, "srgb"),
    _Space("Gamma 2.4 Rec.709", "REC709", _D65, "gamma2.4"),
    _Space("Linear Rec.2020", "REC2020", _D65, "linear"),
    _Space("Gamma 2.4 Rec.2020", "REC2020", _D65, "gamma2.4"),
    _Space("Linear P3-D65", "P3", _D65, "linear"),
    _Space("Display P3", "P3", _D65, "srgb"),
    _Space("CIE-XYZ-D65", None, _D65, "linear"),
    _Space("Raw", None, _D65, "linear", raw=True),
]
_ACES_CCT = _SPACES[2]


def _space_at(index: int, name: str = "") -> _Space:
    """A space by its typed name (overrides the popup), else by index."""
    if name:
        for space in _SPACES:
            if space.name.lower() == name.strip().lower():
                return space
        raise EffectError(f"unknown colour space {name!r}")
    return _SPACES[min(max(int(index), 0), len(_SPACES) - 1)]


def _matrix(a: _Space, b: _Space) -> np.ndarray:
    return np.linalg.inv(b.to_ref(True)) @ a.to_ref(True)


class _Xform:
    """A compiled colour-space conversion: decode, matrix, encode."""

    def __init__(self, a: _Space, b: _Space):
        self.dec = a.tf
        self.enc = b.tf
        if a.raw or b.raw:
            self.m = None
        else:
            m = _matrix(a, b)
            self.m = None if np.all(np.abs(m - _IDENTITY) < 1e-12) else m

    def apply(self, c: np.ndarray) -> np.ndarray:
        out = _tf_decode(self.dec, c)
        if self.m is not None:
            out = out @ self.m.T
        return _tf_encode(self.enc, out)


# -- ASC CDL (cdl.rs) ---------------------------------------------------------

_LUMA = np.array([0.2126, 0.7152, 0.0722])


class _Cdl:
    def __init__(self, slope=None, offset=None, power=None, sat=1.0):
        self.slope = np.array(slope if slope is not None else [1.0, 1.0, 1.0],
                              dtype=np.float64)
        self.offset = np.array(offset if offset is not None else [0.0, 0.0, 0.0],
                               dtype=np.float64)
        self.power = np.array(power if power is not None else [1.0, 1.0, 1.0],
                              dtype=np.float64)
        self.sat = float(sat)

    def __eq__(self, other):
        return (isinstance(other, _Cdl)
                and np.array_equal(self.slope, other.slope)
                and np.array_equal(self.offset, other.offset)
                and np.array_equal(self.power, other.power)
                and self.sat == other.sat)

    def apply(self, c: np.ndarray, clamp: bool) -> np.ndarray:
        v = c * self.slope + self.offset
        if clamp:
            o = np.clip(v, 0.0, 1.0) ** self.power
        else:
            # abs() on the discarded branch: a negative base to a
            # fractional power is NaN in both NumPy and Rust, but the
            # Rust only ever evaluates it for v >= 0.
            o = np.where(v >= 0.0, np.abs(v) ** self.power, v)
        lum = (o * _LUMA).sum(axis=-1, keepdims=True)
        o = lum + self.sat * (o - lum)
        return np.clip(o, 0.0, 1.0) if clamp else o

    def invert(self, c: np.ndarray, clamp: bool) -> np.ndarray:
        if clamp:
            c = np.clip(c, 0.0, 1.0)
        lum = (c * _LUMA).sum(axis=-1, keepdims=True)
        s = self.sat if abs(self.sat) >= 1e-9 else 1e-9
        o = lum + (c - lum) / s
        if clamp:
            o = np.clip(o, 0.0, 1.0)
        pw = np.maximum(self.power, 1e-9)
        u = np.where(o >= 0.0, np.abs(o) ** (1.0 / pw), o)
        sl = np.where(np.abs(self.slope) < 1e-9, 1e-9, self.slope)
        r = (u - self.offset) / sl
        return np.clip(r, 0.0, 1.0) if clamp else r


def _tag(xml: str, name: str):
    i = xml.find(f"<{name}")
    if i < 0:
        return None
    gt = xml.find(">", i)
    if gt < 0:
        return None
    if xml[i:gt].rstrip().endswith("/"):
        return ""
    close = xml.find(f"</{name}>", gt)
    if close < 0:
        return None
    return xml[gt + 1:close]


def _nums3(s: str):
    vals = [float(t) for t in s.split() if _is_float(t)]
    return vals[:3] if len(vals) >= 3 else None


def _is_float(t: str) -> bool:
    try:
        float(t)
        return True
    except ValueError:
        return False


def _parse_cc(block: str) -> _Cdl:
    cdl = _Cdl()
    s = _tag(block, "Slope")
    if s is not None:
        nums = _nums3(s)
        if nums is not None:
            cdl.slope = np.array(nums, dtype=np.float64)
    s = _tag(block, "Offset")
    if s is not None:
        nums = _nums3(s)
        if nums is not None:
            cdl.offset = np.array(nums, dtype=np.float64)
    s = _tag(block, "Power")
    if s is not None:
        nums = _nums3(s)
        if nums is not None:
            cdl.power = np.array(nums, dtype=np.float64)
    s = _tag(block, "Saturation")
    if s is not None:
        with contextlib.suppress(ValueError):
            cdl.sat = float(s.strip())
    return cdl


def _parse_cdl_xml(xml: str) -> list:
    """Every ``<ColorCorrection>`` with its id. The first match may be
    the ``<ColorCorrectionCollection>`` tag itself, whose block runs to
    the first inner close — so a collection's first correction appears
    twice (once with an empty id), exactly as upstream."""
    out = []
    rest = xml
    while True:
        i = rest.find("<ColorCorrection")
        if i < 0:
            break
        after = rest[i:]
        head_end = after.find(">")
        if head_end < 0:
            head_end = len(after)
        head = after[:head_end]
        cdl_id = ""
        k = head.find("id=")
        if k >= 0 and k + 3 < len(head):
            q = head[k + 3]
            s = head[k + 4:]
            e = s.find(q)
            if e >= 0:
                cdl_id = s[:e]
        end = after.find("</ColorCorrection>")
        if end < 0:
            end = len(after)
        else:
            end += len("</ColorCorrection>")
        out.append((cdl_id, _parse_cc(after[:end])))
        rest = after[end:]
    return out


# -- LUT lattices (utility.rs, lut.rs) -----------------------------------------

MAX_LATTICE = 129  # legacy default; NM_MEDIA_LUT_MAX_LATTICE
MAX_1D = 1 << 24  # legacy default; NM_MEDIA_LUT_MAX_1D


def _shape(xs: np.ndarray, ys: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Piecewise-linear interpolation on a curve, clamped at the ends
    (upstream ``shape``). ``xs`` must be increasing."""
    i = np.clip(np.searchsorted(xs, x, side="left"), 1, len(xs) - 1)
    x0, x1 = xs[i - 1], xs[i]
    y0, y1 = ys[i - 1], ys[i]
    t = np.clip((x - x0) / np.maximum(x1 - x0, 1e-12), 0.0, 1.0)
    return y0 + (y1 - y0) * t


class _Lut:
    def __init__(self, n1=0, d1=None, n3=0, d3=None,
                 dmin=None, dmax=None):
        self.n1 = n1
        self.d1 = np.zeros((0, 3)) if d1 is None else np.asarray(d1, dtype=np.float64)
        self.n3 = n3
        self.d3 = (np.zeros((0, 0, 0, 3)) if d3 is None
                   else np.asarray(d3, dtype=np.float64))
        self.dmin = np.zeros(3) if dmin is None else np.asarray(dmin, dtype=np.float64)
        self.dmax = np.ones(3) if dmax is None else np.asarray(dmax, dtype=np.float64)

    def _norm(self, c: np.ndarray) -> np.ndarray:
        return np.clip((c - self.dmin)
                       / np.maximum(self.dmax - self.dmin, 1e-9), 0.0, 1.0)

    def _apply1(self, c: np.ndarray, interp: int) -> np.ndarray:
        t = self._norm(c)
        x = t * (self.n1 - 1)
        if interp == 0:
            idx = np.clip(np.round(x).astype(np.int64), 0, self.n1 - 1)
            return np.stack([self.d1[idx[..., i], i] for i in range(3)], axis=-1)
        i0 = np.clip(np.floor(x).astype(np.int64), 0, self.n1 - 2)
        f = x - i0
        lo = np.stack([self.d1[i0[..., i], i] for i in range(3)], axis=-1)
        hi = np.stack([self.d1[i0[..., i] + 1, i] for i in range(3)], axis=-1)
        return lo + (hi - lo) * f

    def _lattice_idx(self, t: np.ndarray):
        s = self.n3 - 1
        v = t * s
        i = np.clip(np.floor(v).astype(np.int64), 0, self.n3 - 2)
        return i, v - i

    def _at(self, r, g, b):
        return self.d3[b, g, r]

    def _nearest3(self, t: np.ndarray) -> np.ndarray:
        idx = np.clip(np.round(t * (self.n3 - 1)).astype(np.int64),
                      0, self.n3 - 1)
        return self.d3[idx[..., 2], idx[..., 1], idx[..., 0]]

    def _trilinear3(self, t: np.ndarray) -> np.ndarray:
        (r, fr), (g, fg), (b, fb) = (self._lattice_idx(t[..., 0]),
                                      self._lattice_idx(t[..., 1]),
                                      self._lattice_idx(t[..., 2]))

        def lerp(a, bb, f):
            return a + (bb - a) * f[..., None]

        c00 = lerp(self._at(r, g, b), self._at(r + 1, g, b), fr)
        c10 = lerp(self._at(r, g + 1, b), self._at(r + 1, g + 1, b), fr)
        c01 = lerp(self._at(r, g, b + 1), self._at(r + 1, g, b + 1), fr)
        c11 = lerp(self._at(r, g + 1, b + 1), self._at(r + 1, g + 1, b + 1), fr)
        return lerp(lerp(c00, c10, fg), lerp(c01, c11, fg), fb)

    def _tetra3(self, t: np.ndarray) -> np.ndarray:
        (r, fr), (g, fg), (b, fb) = (self._lattice_idx(t[..., 0]),
                                      self._lattice_idx(t[..., 1]),
                                      self._lattice_idx(t[..., 2]))
        c000 = self._at(r, g, b)
        c111 = self._at(r + 1, g + 1, b + 1)
        c100 = self._at(r + 1, g, b)
        c010 = self._at(r, g + 1, b)
        c001 = self._at(r, g, b + 1)
        c110 = self._at(r + 1, g + 1, b)
        c101 = self._at(r + 1, g, b + 1)
        c011 = self._at(r, g + 1, b + 1)
        fr_gt_fg = fr > fg
        fg_gt_fb = fg > fb
        fr_gt_fb = fr > fb
        fb_gt_fg = fb > fg
        fb_gt_fr = fb > fr
        w1 = np.where(fr_gt_fg,
                      np.where(fg_gt_fb, fr, np.where(fr_gt_fb, fr, fb)),
                      np.where(fb_gt_fg, fb, np.where(fb_gt_fr, fg, fg)))
        w2 = np.where(fr_gt_fg,
                      np.where(fg_gt_fb, fg, np.where(fr_gt_fb, fb, fr)),
                      np.where(fb_gt_fg, fg, np.where(fb_gt_fr, fb, fr)))
        w3 = np.where(fr_gt_fg,
                      np.where(fg_gt_fb, fb, np.where(fr_gt_fb, fg, fg)),
                      np.where(fb_gt_fg, fr, np.where(fb_gt_fr, fr, fb)))
        # The branch table is the Rust `tetra` in utility.rs; the
        # conditions need [..., None] — a (H, W) mask cannot select
        # between (H, W, 3) corners.
        p1 = np.where(fr_gt_fg[..., None],
                      np.where(fg_gt_fb[..., None], c100,
                               np.where(fr_gt_fb[..., None], c100, c001)),
                      np.where(fb_gt_fg[..., None], c001,
                               np.where(fb_gt_fr[..., None], c010, c010)))
        p2 = np.where(fr_gt_fg[..., None],
                      np.where(fg_gt_fb[..., None], c110,
                               np.where(fr_gt_fb[..., None], c101, c101)),
                      np.where(fb_gt_fg[..., None], c011,
                               np.where(fb_gt_fr[..., None], c011, c110)))
        return (c000 + w1[..., None] * (p1 - c000)
                + w2[..., None] * (p2 - p1)
                + w3[..., None] * (c111 - p2))

    def apply_interp(self, c: np.ndarray, interp: int) -> np.ndarray:
        out = c
        if self.n1 > 1:
            out = self._apply1(out, interp)
        if self.n3 > 1:
            t = self._norm(out)
            if interp == 0:
                out = self._nearest3(t)
            elif interp == 1:
                out = self._trilinear3(t)
            else:
                out = self._tetra3(t)
        return out

    def apply_inv1(self, c: np.ndarray) -> np.ndarray:
        """Exact per-channel inversion of a (monotone) 1D table."""
        out = np.empty_like(c)
        grid = self.dmin[:, None] + (self.dmax - self.dmin)[:, None] \
            * np.arange(self.n1)[None, :] / (self.n1 - 1)
        for i in range(3):
            out[..., i] = _shape(self.d1[:, i], grid[i], c[..., i])
        return out


def _parse_cube(text: str):
    lut = _Lut()
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        key = parts[0]
        if key == "TITLE":
            continue
        if key == "LUT_1D_SIZE":
            if len(parts) < 2:
                return None
            try:
                lut.n1 = int(parts[1])
            except ValueError:
                return None
        elif key == "LUT_3D_SIZE":
            if len(parts) < 2:
                return None
            try:
                lut.n3 = int(parts[1])
            except ValueError:
                return None
        elif key == "DOMAIN_MIN":
            vals = _floats(parts[1:4])
            if vals is None:
                return None
            lut.dmin = np.array(vals)
        elif key == "DOMAIN_MAX":
            vals = _floats(parts[1:4])
            if vals is None:
                return None
            lut.dmax = np.array(vals)
        elif key in ("LUT_1D_INPUT_RANGE", "LUT_3D_INPUT_RANGE"):
            vals = _floats(parts[1:3])
            if vals is None:
                return None
            lut.dmin = np.array([vals[0]] * 3)
            lut.dmax = np.array([vals[1]] * 3)
        elif key[0].isalpha():
            continue
        else:
            vals = _floats(parts[:3])
            if vals is None:
                return None
            rows.append(vals)
    need1 = lut.n1
    need3 = lut.n3 * lut.n3 * lut.n3
    if ((lut.n1 == 0 and lut.n3 == 0) or lut.n1 == 1 or lut.n3 == 1
            or len(rows) != need1 + need3 or lut.n3 > 256):
        return None
    lut.d1 = np.array(rows[:need1], dtype=np.float64).reshape(-1, 3)
    d3 = np.array(rows[need1:], dtype=np.float64)
    lut.d3 = d3.reshape(lut.n3, lut.n3, lut.n3, 3) if lut.n3 else d3
    return lut


def _floats(tokens):
    try:
        return [float(t) for t in tokens]
    except ValueError:
        return None


def _parse_spimtx(text: str):
    vals = _floats(text.split())
    if vals is None or len(vals) != 12 or not all(math.isfinite(v) for v in vals):
        return None
    m = np.zeros((3, 3))
    offset = np.zeros(3)
    for r in range(3):
        m[r] = vals[r * 4:r * 4 + 3]
        offset[r] = vals[r * 4 + 3] / 65535.0
    # The payload is the (matrix, offset) pair: _FileXform takes
    # (kind, payload, shaper), so a bare 3-tuple would land the
    # offset in the shaper slot and the apply would unpack the
    # matrix itself.
    return ("matrix", (m, offset))


def _parse_spi1d(text: str):
    from_lo, from_hi = 0.0, 1.0
    n = 0
    comps = 1
    values = []
    body = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if body:
            if line.startswith("}"):
                break
            vals = _floats(line.split())
            if vals is None:
                return None
            values.extend(vals)
            continue
        parts = line.split()
        if parts[0] == "{":
            body = True
        elif parts[0] == "From":
            vals = _floats(parts[1:3])
            if vals is None or len(vals) != 2:
                return None
            from_lo, from_hi = vals
        elif parts[0] == "Length":
            try:
                n = int(parts[1])
            except (IndexError, ValueError):
                return None
        elif parts[0] == "Components":
            try:
                comps = int(parts[1])
            except (IndexError, ValueError):
                return None
    _c1d = max_lut_1d()
    if (n < 2 or (_c1d and n > _c1d) or comps not in (1, 3)
            or len(values) != n * comps or from_hi <= from_lo
            or not math.isfinite(from_lo) or not math.isfinite(from_hi)):
        return None
    d1 = []
    for k in range(n):
        chunk = values[k * comps:(k + 1) * comps]
        d1.append(chunk if comps == 3 else [chunk[0]] * 3)
    return _Lut(n1=n, d1=np.array(d1, dtype=np.float64),
                dmin=np.array([from_lo] * 3), dmax=np.array([from_hi] * 3))


def _parse_spi3d(text: str):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith("SPILUT"):
        return None
    if len(lines) < 3:
        return None
    size = _floats(lines[2].split())
    if size is None or len(size) != 3:
        return None
    n = int(size[0]) if size[0] == int(size[0]) else 0
    _lat = max_lut_lattice()
    if (size[0] != n or any(s != n for s in size) or n < 2
            or (_lat and n > _lat)):
        return None
    d3 = np.zeros((n, n, n, 3))
    seen = 0
    for line in lines[3:]:
        parts = line.split()
        if len(parts) != 6:
            return None
        try:
            r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
            col = [float(parts[3]), float(parts[4]), float(parts[5])]
        except ValueError:
            return None
        if r >= n or g >= n or b >= n:
            return None
        d3[b, g, r] = col
        seen += 1
    if seen != n * n * n:
        return None
    return _Lut(n3=n, d3=d3)


def _parse_3dl(text: str):
    mesh = None
    rows = []
    out_bits = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("<"):
            continue
        if line[0].isalpha():
            parts = line.split()
            if parts[0].lower() == "mesh" and len(parts) >= 3:
                with contextlib.suppress(ValueError):
                    out_bits = int(parts[2])
            continue
        vals = _floats(line.split())
        if vals is None:
            return None
        if len(vals) > 3 and mesh is None and not rows:
            mesh = vals
        elif len(vals) == 3:
            rows.append(vals)
        else:
            return None
    if mesh is None and len(rows) == 28:
        n_root = round(len(rows) ** (1.0 / 3.0))
        if n_root ** 3 != len(rows):
            mesh = rows.pop(0)
    n = len(mesh) if mesh is not None else round(len(rows) ** (1.0 / 3.0))
    if n < 2 or len(rows) != n * n * n:
        return None
    maxv = max((max(r) for r in rows), default=0.0)
    if out_bits is not None and 0 < out_bits < 32:
        out_max = float((1 << out_bits) - 1)
    else:
        out_max = next((m for m in (255.0, 1023.0, 4095.0, 65535.0)
                        if maxv <= m), max(maxv, 1.0))
    d3 = np.zeros((n, n, n, 3))
    for k, row in enumerate(rows):
        ri, gi, bi = k // (n * n), (k // n) % n, k % n
        d3[bi, gi, ri] = np.array(row) / out_max
    return _Lut(n3=n, d3=d3)


def _parse_csp(text: str):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or not lines[0].startswith("CSPLUTV100"):
        return None
    if len(lines) < 2:
        return None
    kind = lines[1]
    idx = 2
    if idx < len(lines) and lines[idx].startswith("BEGIN METADATA"):
        while idx < len(lines) and not lines[idx].startswith("END METADATA"):
            idx += 1
        idx += 1
    shaper = []
    for _ in range(3):
        if idx >= len(lines):
            return None
        try:
            n = int(lines[idx])
        except ValueError:
            return None
        idx += 1
        if idx + 1 >= len(lines):
            return None
        ins = _floats(lines[idx].split())
        outs = _floats(lines[idx + 1].split())
        idx += 2
        if ins is None or outs is None or len(ins) != n or len(outs) != n \
                or n < 2:
            return None
        shaper.append(list(zip(ins, outs, strict=True)))
    if kind.startswith("3D"):
        if idx >= len(lines):
            return None
        sz = _floats(lines[idx].split())
        idx += 1
        if sz is None or len(sz) != 3 or sz[0] != sz[1] or sz[1] != sz[2]:
            return None
        n = sz[0]
        _lat = max_lut_lattice()
        if n != int(n) or n < 2 or (_lat and n > _lat):
            return None
        n = int(n)
        d3 = np.zeros((n, n, n, 3))
        for k in range(n * n * n):
            if idx >= len(lines):
                return None
            vals = _floats(lines[idx].split())
            idx += 1
            if vals is None or len(vals) != 3:
                return None
            d3.flat[k * 3:(k + 1) * 3] = vals
        return ("lut", _Lut(n3=n, d3=d3), shaper)
    n = None
    if idx >= len(lines):
        return None
    try:
        n = int(lines[idx])
    except ValueError:
        return None
    idx += 1
    _c1d = max_lut_1d()
    if n < 2 or (_c1d and n > _c1d):
        return None
    d1 = []
    for _ in range(n):
        if idx >= len(lines):
            return None
        vals = _floats(lines[idx].split())
        idx += 1
        if vals is None or len(vals) != 3:
            return None
        d1.append(vals)
    return ("lut", _Lut(n1=n, d1=np.array(d1, dtype=np.float64)), shaper)


class _FileXform:
    """A loaded transform file: a LUT (+ optional shaper), a CDL list,
    or a matrix with offset."""

    def __init__(self, kind, payload, shaper=None):
        self.kind = kind
        self.payload = payload
        self.shaper = shaper

    def _fwd(self, c: np.ndarray, interp: int) -> np.ndarray:
        if self.shaper is not None:
            out = np.empty_like(c)
            for i in range(3):
                xs = np.array([p[0] for p in self.shaper[i]])
                ys = np.array([p[1] for p in self.shaper[i]])
                out[..., i] = _shape(xs, ys, c[..., i])
            c = out
        return self.payload.apply_interp(c, interp)

    def apply(self, c: np.ndarray, interp: int, inverse: bool,
              ccc_id: str) -> np.ndarray:
        if self.kind == "cdl":
            cdl = next((cdl for cid, cdl in self.payload
                        if ccc_id and cid == ccc_id), None)
            if cdl is None:
                cdl = self.payload[0][1] if self.payload else _Cdl()
            return cdl.invert(c, True) if inverse else cdl.apply(c, True)
        if self.kind == "matrix":
            m, offset = self.payload
            if not inverse:
                return c @ m.T + offset
            det = float(np.linalg.det(m))
            if abs(det) < 1e-12:
                return c
            return (c - offset) @ np.linalg.inv(m).T
        if not inverse:
            return self._fwd(c, interp)
        lut = self.payload
        if lut.n3 == 0:
            x = c
            if lut.n1 > 1:
                x = lut.apply_inv1(c)
            if self.shaper is not None:
                out = np.empty_like(x)
                for i in range(3):
                    xs = np.array([p[1] for p in self.shaper[i]])
                    ys = np.array([p[0] for p in self.shaper[i]])
                    out[..., i] = _shape(xs, ys, x[..., i])
                x = out
            return x
        x = c.copy()
        for _ in range(40):
            y = self._fwd(x, interp)
            e = c - y
            if np.all(np.abs(e) < 1e-6):
                break
            update = np.abs(e).max(axis=-1) >= 1e-6
            x = np.where(update[..., None], x + e, x)
        return x


def _parse_file(text: str, ext: str):
    """Upstream ``parse_file``: format by extension or content."""
    ext = ext.lower()
    if ext in ("cc", "ccc", "cdl") or "<ColorCorrection" in text:
        v = _parse_cdl_xml(text)
        return _FileXform("cdl", v) if v else None
    if ext == "csp" or text.lstrip().startswith("CSPLUTV100"):
        parsed = _parse_csp(text)
        return _FileXform(*parsed) if parsed else None
    if ext == "spimtx":
        parsed = _parse_spimtx(text)
        return _FileXform(*parsed) if parsed else None
    if ext == "spi1d" or text.lstrip().startswith("Version"):
        lut = _parse_spi1d(text)
        return _FileXform("lut", lut) if lut is not None else None
    if ext == "spi3d" or text.lstrip().startswith("SPILUT"):
        lut = _parse_spi3d(text)
        return _FileXform("lut", lut) if lut is not None else None
    if ext == "cube" or "LUT_3D_SIZE" in text or "LUT_1D_SIZE" in text:
        lut = _parse_cube(text)
        return _FileXform("lut", lut) if lut is not None else None
    lut = _parse_3dl(text)
    return _FileXform("lut", lut) if lut is not None else None


def _parse_format(text: str, fmt: str):
    """The Devon ``format`` parameter: route the parser explicitly."""
    if fmt == "cube":
        lut = _parse_cube(text)
        return _FileXform("lut", lut) if lut is not None else None
    if fmt == "3dl":
        lut = _parse_3dl(text)
        return _FileXform("lut", lut) if lut is not None else None
    if fmt == "spi1d":
        lut = _parse_spi1d(text)
        return _FileXform("lut", lut) if lut is not None else None
    if fmt == "spi3d":
        lut = _parse_spi3d(text)
        return _FileXform("lut", lut) if lut is not None else None
    if fmt == "spimtx":
        parsed = _parse_spimtx(text)
        return _FileXform(*parsed) if parsed else None
    if fmt == "csp":
        parsed = _parse_csp(text)
        return _FileXform(*parsed) if parsed else None
    if fmt == "cdl":
        v = _parse_cdl_xml(text)
        return _FileXform("cdl", v) if v else None
    return None


_FILE_CACHE: dict = {}


def _load_file(src: str, fmt: str = "Auto"):
    """Upstream ``load_file``: inline text (contains a newline) or a
    file path; unparsable or missing files pass through (``None``)."""
    key = (src, fmt)
    if key in _FILE_CACHE:
        return _FILE_CACHE[key]
    src_t = src.strip()
    parsed = None
    if src_t:
        if "\n" in src:
            parsed = (_parse_format(src, fmt) if fmt != "Auto"
                      else _parse_file(src, ""))
        else:
            try:
                text = Path(src_t).read_text(encoding="utf-8", errors="strict")
            except (OSError, ValueError, UnicodeDecodeError):
                text = None
            if text is not None:
                ext = Path(src_t).suffix.lstrip(".")
                parsed = (_parse_format(text, fmt) if fmt != "Auto"
                          else _parse_file(text, ext))
    _FILE_CACHE[key] = parsed
    return parsed


# -- shared pixel mapping -----------------------------------------------------

def _map_px(premul: np.ndarray, f) -> np.ndarray:
    """Upstream ``map_px``: apply ``f`` to the straight colour of every
    pixel with alpha > 0, and re-premultiply."""
    c, a = _straight(premul)
    out = np.zeros_like(premul)
    out[..., :3] = f(c) * a[..., None]
    out[..., 3] = a
    return out


def _save_rgb(premul: np.ndarray) -> Image.Image:
    """The LUT/OCIO effects are colour effects: they return RGB (the
    straight colour, alpha dropped), while the keying family returns
    RGBA so a composition can keep the matte."""
    return _save_rgba(premul).convert("RGB")


# -- the effects ---------------------------------------------------------------

def _ocio_file(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.ociofile — apply a LUT / CDL / matrix file to the image."""
    v = check_params(params, PARAM_SPECS["ocio_file"])
    xform = _load_file(v["file"], _FORMAT_NAMES[v["format"]])
    if xform is None:
        return img
    interp = 0 if v["interpolation"] == 0 else (
        1 if v["interpolation"] == 1 else 2)
    inv = v["direction"] == 1
    ccc_id = v["ccc_id"]
    return _save_rgb(_map_px(
        _load(img), lambda c: xform.apply(c, interp, inv, ccc_id)))


def _ocio_cdl(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.ociocdl — an ASC CDL correction from parameters."""
    v = check_params(params, PARAM_SPECS["ocio_cdl"])
    cdl = _Cdl(slope=[v["slope_red"], v["slope_green"], v["slope_blue"]],
               offset=[v["offset_red"], v["offset_green"], v["offset_blue"]],
               power=[max(v["power_red"], 0.0), max(v["power_green"], 0.0),
                      max(v["power_blue"], 0.0)],
               sat=max(v["saturation"], 0.0))
    if cdl == _Cdl():
        return img
    clamp = v["style"] == 0
    inv = v["direction"] == 1
    f = (lambda c: cdl.invert(c, clamp)) if inv \
        else (lambda c: cdl.apply(c, clamp))
    return _save_rgb(_map_px(_load(img), f))


def _ocio_colorspace(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.ociocolorspace — convert between built-in spaces."""
    v = check_params(params, PARAM_SPECS["ocio_colorspace"])
    if v["config"] == 1:
        # A custom .ocio config can't be read here (its host UI carries
        # the warning); upstream passes the pixels through.
        return img
    a = _space_at(v["source"], v["source_name"])
    z = _space_at(v["destination"], v["destination_name"])
    if v["direction"] == 1:
        a, z = z, a
    if a.name == z.name:
        return img
    x = _Xform(a, z)
    return _save_rgb(_map_px(_load(img), x.apply))


def _tonemap(v: np.ndarray) -> np.ndarray:
    return np.where(v <= 0.0, v, v * (1.0 + v / 256.0) / (1.0 + v))


def _tonemap_inv(y: np.ndarray) -> np.ndarray:
    a = 1.0 / 256.0
    b = 1.0 - y
    disc = np.maximum(b * b + 4.0 * a * y, 0.0)
    return np.where(y <= 0.0, y, (-b + np.sqrt(disc)) / (2.0 * a))


def _display_xform(input_space: _Space, display: int, view: int,
                   inverse: bool):
    """Upstream ``display_xform``: input space through a display + view."""
    prims, tf = [("REC709", "srgb"), ("REC709", "gamma2.4"),
                 ("P3", "srgb"), ("REC2020", "pq")][display]
    disp = _Space("display", prims, _D65, "linear")
    lin_in = _Space(input_space.name, input_space.prims, input_space.white,
                    "linear", input_space.raw)
    raw = view == 2 or input_space.raw
    m_in = _Xform(lin_in, disp)
    m_out = _Xform(disp, lin_in)
    in_tf = input_space.tf

    def f(c: np.ndarray) -> np.ndarray:
        if raw:
            return c
        if not inverse:
            lin = _tf_decode(in_tf, c)
            d = m_in.apply(lin)
            if view == 1:
                d = _tonemap(d)
            return _tf_encode(tf, d)
        d = _tf_decode(tf, c)
        if view == 1:
            d = _tonemap_inv(d)
        return _tf_encode(in_tf, m_out.apply(d))

    return f


def _ocio_display(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.ociodisplay — view an input space on a display."""
    v = check_params(params, PARAM_SPECS["ocio_display"])
    if v["config"] == 1:
        return img
    input_space = _space_at(v["source"], v["source_name"])
    display = v["display"]
    if v["display_name"]:
        for i, name in enumerate(DISPLAY_NAMES):
            if name.lower() == v["display_name"].strip().lower():
                display = i
                break
        else:
            raise EffectError(f"unknown display {v['display_name']!r}")
    view = v["view"]
    if v["view_name"]:
        for i, name in enumerate(VIEW_NAMES):
            if name.lower() == v["view_name"].strip().lower():
                view = i
                break
        else:
            raise EffectError(f"unknown view {v['view_name']!r}")
    f = _display_xform(input_space, display, view, v["direction"] == 1)
    return _save_rgb(_map_px(_load(img), f))


_GREY_CCT = 0.4135884024924421  # ACEScct of 0.18


def _looks():
    def c(slope, offset, sat):
        return _Cdl(slope=slope, offset=offset, sat=sat)
    return [
        ("Warm", c([1.04, 1.0, 0.94], [0.0, 0.0, 0.0], 1.0)),
        ("Cool", c([0.95, 1.0, 1.06], [0.0, 0.0, 0.0], 1.0)),
        ("High Contrast", c([1.25, 1.25, 1.25],
                            [_GREY_CCT * (1.0 - 1.25)] * 3, 1.0)),
        ("Low Contrast", c([0.8, 0.8, 0.8],
                           [_GREY_CCT * (1.0 - 0.8)] * 3, 1.0)),
        ("Desaturated", c([1.0, 1.0, 1.0], [0.0, 0.0, 0.0], 0.6)),
        ("Vivid", c([1.0, 1.0, 1.0], [0.0, 0.0, 0.0], 1.3)),
    ]


def _parse_looks(s: str):
    all_looks = _looks()
    out = []
    for token in re.split(r"[, :]", s):
        token = token.strip()
        if not token:
            continue
        if token.startswith("-"):
            inv, name = True, token[1:].strip()
        else:
            inv, name = False, token.lstrip("+").strip()
        for look_name, cdl in all_looks:
            if look_name.lower() == name.lower():
                out.append((cdl, inv))
                break
    return out


def _ocio_look(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.ociolook — built-in looks, applied as CDLs in ACEScct."""
    v = check_params(params, PARAM_SPECS["ocio_look"])
    lst = _parse_looks(v["looks"])
    pick = v["look"]
    if pick > 0:
        lst.insert(0, (_looks()[pick - 1][1], False))
    if not lst:
        return img
    src = _space_at(v["source"], v["source_name"])
    dst = _space_at(v["destination"], v["destination_name"])
    inv = v["direction"] == 1
    a, z = (dst, src) if inv else (src, dst)
    to_p = _Xform(a, _ACES_CCT)
    from_p = _Xform(_ACES_CCT, z)
    if inv:
        lst = list(reversed(lst))

    def f(c: np.ndarray) -> np.ndarray:
        out = to_p.apply(c).astype(np.float64)
        for cdl, li in lst:
            out = cdl.invert(out, False) if li != inv else cdl.apply(out, False)
        return from_p.apply(out.astype(np.float64))

    return _save_rgb(_map_px(_load(img), f))


def _sample_mean(premul: np.ndarray, pt, r: float) -> np.ndarray:
    """Upstream ``sample_mean``: mean straight colour of a square of
    half-size ``r`` around a layer point, weighted by alpha."""
    h, w = premul.shape[:2]
    cx, cy = pt
    rr = max(r, 0.5)
    x0 = max(math.floor(cx - rr), 0)
    x1 = min(math.ceil(cx + rr), w)
    y0 = max(math.floor(cy - rr), 0)
    y1 = min(math.ceil(cy + rr), h)
    acc = premul[y0:y1, x0:x1].sum(axis=(0, 1))
    if acc[3] <= 1e-9:
        return np.zeros(3)
    return acc[:3] / acc[3]


def _curve3(xs, ys, v: np.ndarray) -> np.ndarray:
    """Upstream ``curve3``: piecewise-linear through (0,0), the three
    samples and (1,1)."""
    pts = [(0.0, 0.0)]
    for x, y in sorted(zip(xs, ys, strict=True)):
        if x > pts[-1][0] + 1e-4 and x < 1.0 - 1e-4:
            pts.append((x, y))
    pts.append((1.0, 1.0))
    xs_arr = np.array([p[0] for p in pts])
    ys_arr = np.array([p[1] for p in pts])
    return _shape(xs_arr, ys_arr, v)


def _color_stabilizer(img: Image.Image, params: dict) -> Image.Image:
    """ec.color.colorstabilizer — match an image to a reference frame."""
    v = check_params(params, PARAM_SPECS["color_stabilizer"])
    if not v["reference"]:
        return img
    try:
        ref = _load(Image.open(v["reference"]).convert("RGBA"))
    except (OSError, ValueError):
        return img
    premul = _load(img)
    r = v["sample_size"]
    rb = _sample_mean(ref, v["black_point"], r)
    rm = _sample_mean(ref, v["mid_point"], r)
    rw = _sample_mean(ref, v["white_point"], r)
    cb = _sample_mean(premul, v["black_point"], r)
    cm = _sample_mean(premul, v["mid_point"], r)
    cw = _sample_mean(premul, v["white_point"], r)
    c, a0 = _straight(premul)
    mode = v["mode"]
    if mode == 0:
        out_c = c + (rb - cb)
    elif mode == 1:
        out_c = np.empty_like(c)
        for i in range(3):
            denom = cw[i] - cb[i]
            if abs(denom) < 1e-9:
                out_c[..., i] = c[..., i] + (rb[i] - cb[i])
            else:
                out_c[..., i] = rb[i] + (c[..., i] - cb[i]) \
                    * (rw[i] - rb[i]) / denom
    else:
        out_c = np.empty_like(c)
        for i in range(3):
            out_c[..., i] = _curve3([cb[i], cm[i], cw[i]],
                                    [rb[i], rm[i], rw[i]], c[..., i])
    return _save_rgb(_premul(out_c, a0))


def _profile(index: int):
    """Upstream ``profile``: (space, linear-by-default). The project
    working space is sRGB (Devon has no per-project working space in
    the still-image path)."""
    ws = {
        1: _Space("sRGB", "REC709", _D65, "srgb"),
        2: _Space("Rec.709", "REC709", _D65, "gamma2.4"),
        3: _Space("Rec.2020", "REC2020", _D65, "gamma2.4"),
        4: _Space("Display P3", "P3", _D65, "srgb"),
        5: _Space("ACEScg", "AP1", _ACES_WHITE, "linear"),
        6: _Space("ACES2065-1", "AP0", _ACES_WHITE, "linear"),
    }
    if index == 0:
        return _Space("sRGB", "REC709", _D65, "srgb"), False
    return ws[index], index in (5, 6)


def _compress_gamut(c: np.ndarray, luma: np.ndarray) -> np.ndarray:
    """Upstream ``compress_gamut``: pull out-of-gamut colours toward
    their luminance just enough to bring every channel to >= 0."""
    lum = (c * luma).sum(axis=-1, keepdims=True)
    mn = c.min(axis=-1, keepdims=True)
    out = np.where(lum <= 0.0, np.maximum(c, 0.0), c)
    t = np.clip(lum / np.maximum(lum - mn, 1e-12), 0.0, 1.0)
    return np.where((lum > 0.0) & (mn < 0.0), lum + (c - lum) * t, out)


def _color_profile_converter(img: Image.Image, params: dict) -> Image.Image:
    """ec.utility.colorprofileconverter — convert between colour
    profiles with a rendering intent."""
    v = check_params(params, PARAM_SPECS["color_profile_converter"])
    inp, in_lin_default = _profile(v["source"])
    out, out_lin_default = _profile(v["destination"])
    in_lin = v["linearize_input_profile"] \
        or (in_lin_default and v["source"] == 0)
    out_lin = v["linearize_output_profile"] \
        or (out_lin_default and v["destination"] == 0)
    intent = v["intent"]
    dec = "linear" if in_lin else inp.tf
    enc = "linear" if out_lin else out.tf
    m = np.linalg.inv(out.to_ref(False)) @ inp.to_ref(False) if intent == 3 else _matrix(inp, out)
    identity = dec == enc and bool(
        np.all(np.abs(m - _IDENTITY) < 1e-9))
    if identity:
        return img
    out_luma = out.to_ref(True)[1]

    def f(c: np.ndarray) -> np.ndarray:
        lin = _tf_decode(dec, c)
        o = lin @ m.T
        if intent == 0:
            o = _compress_gamut(o, out_luma)
        elif intent == 2:
            o = np.maximum(o, 0.0)
        return _tf_encode(enc, o)

    return _save_rgb(_map_px(_load(img), f))


EFFECTS = {
    "ocio_file": _ocio_file,
    "ocio_cdl": _ocio_cdl,
    "ocio_colorspace": _ocio_colorspace,
    "ocio_display": _ocio_display,
    "ocio_look": _ocio_look,
    "color_stabilizer": _color_stabilizer,
    "color_profile_converter": _color_profile_converter,
}
