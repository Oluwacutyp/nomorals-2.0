"""Typed effect parameters — shared by the raster effect modules.

The original 21 effects validate numbers only (see
:func:`nomorals.media.effects.effects._check`). The keying and LUT
families need richer parameters — colours, enums, booleans, file
paths, points and rects — so their specs live here as plain dicts
and :func:`check_params` resolves them to the values the
implementations consume:

* ``number``  — a float, range-checked; ``(default, min, max)``.
* ``color``   — ``[r, g, b]`` 0..255 in, ``(r, g, b)`` 0..1 out.
* ``enum``    — an index or an option name in, the index out.
* ``boolean`` — a real ``bool`` in (``1`` is not a bool), out as-is.
* ``string``  — a ``str`` in, out as-is (file path or inline text).
* ``point``   — ``[x, y]`` image pixels in, a float pair out.
* ``rect``    — ``[x0, y0, x1, y1]`` 0..1 fractions in, a float
  4-tuple out, with ``x0 <= x1`` and ``y0 <= y1``.

:func:`public_params` renders a spec the way
:func:`nomorals.media.effects.effects.effect_params` returns it.
``EffectError`` lives here so the effect modules can raise it
without importing the registry (which imports them).
"""

from __future__ import annotations

import math
from typing import Any

__all__ = [
    "EffectError",
    "boolean",
    "check_params",
    "color",
    "enum",
    "num",
    "point",
    "public_params",
    "rect",
    "string",
]


class EffectError(ValueError):
    """Unknown effect, unknown parameter, or an out-of-range value."""


# -- spec builders ---------------------------------------------------------

def num(default: float, lo: float | None = None,
        hi: float | None = None) -> dict[str, Any]:
    return {"kind": "number", "default": float(default),
            "min": lo, "max": hi}


def color(default: tuple[float, float, float] | list[float]) -> dict[str, Any]:
    if len(default) != 3:
        raise EffectError(f"color default must be [r, g, b], got {default!r}")
    return {"kind": "color",
            "default": [float(c) for c in default]}


def enum(default: str, options: list[str]) -> dict[str, Any]:
    if default not in options:
        raise EffectError(
            f"enum default {default!r} not in options {options}")
    return {"kind": "enum", "default": default, "options": list(options)}


def boolean(default: bool) -> dict[str, Any]:
    return {"kind": "boolean", "default": bool(default)}


def string(default: str = "") -> dict[str, Any]:
    return {"kind": "string", "default": str(default)}


def point(default: tuple[float, float] | list[float]) -> dict[str, Any]:
    if len(default) != 2:
        raise EffectError(f"point default must be [x, y], got {default!r}")
    return {"kind": "point", "default": [float(default[0]),
                                         float(default[1])]}


def rect(default: tuple[float, float, float, float]
         | list[float]) -> dict[str, Any]:
    if len(default) != 4:
        raise EffectError(
            f"rect default must be [x0, y0, x1, y1], got {default!r}")
    return {"kind": "rect", "default": [float(v) for v in default]}


# -- validation ------------------------------------------------------------

def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _finite(value: Any, name: str) -> float:
    if not _is_number(value) or not math.isfinite(float(value)):
        raise EffectError(
            f"parameter {name!r} must be a finite number, got {value!r}")
    return float(value)


def check_params(params: dict[str, Any],
                 spec: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Validate ``params`` against ``spec``; return resolved values."""
    unknown = set(params) - set(spec)
    if unknown:
        raise EffectError(f"unknown parameter(s): {sorted(unknown)}")
    out: dict[str, Any] = {}
    for name, pspec in spec.items():
        kind = pspec["kind"]
        value = params.get(name, pspec["default"])
        if kind == "number":
            value = _finite(value, name)
            lo, hi = pspec.get("min"), pspec.get("max")
            if lo is not None and value < lo or hi is not None and value > hi:
                raise EffectError(
                    f"parameter {name!r}={value} out of range [{lo}, {hi}]")
            out[name] = value
        elif kind == "color":
            if (not isinstance(value, (list, tuple)) or len(value) != 3
                    or any(not _is_number(c) or c < 0 or c > 255
                           for c in value)):
                raise EffectError(
                    f"parameter {name!r} must be [r, g, b] 0..255, "
                    f"got {value!r}")
            out[name] = (float(value[0]) / 255.0, float(value[1]) / 255.0,
                         float(value[2]) / 255.0)
        elif kind == "enum":
            options = pspec["options"]
            if isinstance(value, bool) or not isinstance(value, (int, str)):
                raise EffectError(
                    f"parameter {name!r} must be an option index or name, "
                    f"got {value!r}")
            if isinstance(value, int):
                if not 0 <= value < len(options):
                    raise EffectError(
                        f"parameter {name!r}={value} out of range "
                        f"[0, {len(options) - 1}]")
                out[name] = value
            else:
                if value in options:
                    out[name] = options.index(value)
                else:
                    lowered = [o.lower() for o in options]
                    if value.lower() in lowered:
                        out[name] = lowered.index(value.lower())
                    else:
                        raise EffectError(
                            f"parameter {name!r}={value!r} is not one of "
                            f"{options}")
        elif kind == "boolean":
            if type(value) is not bool:
                raise EffectError(
                    f"parameter {name!r} must be a boolean, got {value!r}")
            out[name] = value
        elif kind == "string":
            if not isinstance(value, str):
                raise EffectError(
                    f"parameter {name!r} must be a string, got {value!r}")
            out[name] = value
        elif kind == "point":
            if (not isinstance(value, (list, tuple)) or len(value) != 2):
                raise EffectError(
                    f"parameter {name!r} must be [x, y], got {value!r}")
            out[name] = (_finite(value[0], name), _finite(value[1], name))
        elif kind == "rect":
            if (not isinstance(value, (list, tuple)) or len(value) != 4):
                raise EffectError(
                    f"parameter {name!r} must be [x0, y0, x1, y1], "
                    f"got {value!r}")
            vals = tuple(_finite(v, name) for v in value)
            if (any(v < 0.0 or v > 1.0 for v in vals)
                    or vals[0] > vals[2] or vals[1] > vals[3]):
                raise EffectError(
                    f"parameter {name!r} must be a 0..1 rect with "
                    f"x0 <= x1 and y0 <= y1, got {value!r}")
            out[name] = vals
        else:  # pragma: no cover - a spec bug, not a caller error
            raise EffectError(f"unknown parameter kind {kind!r} for {name!r}")
    return out


def public_params(spec: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The ``effect_params`` rendering of a typed spec."""
    out: dict[str, dict[str, Any]] = {}
    for name, pspec in spec.items():
        kind = pspec["kind"]
        if kind == "number":
            out[name] = {"default": pspec["default"],
                         "min": pspec.get("min"), "max": pspec.get("max")}
        elif kind == "color":
            out[name] = {"kind": "color", "default": list(pspec["default"])}
        elif kind == "enum":
            out[name] = {"kind": "enum", "default": pspec["default"],
                         "options": list(pspec["options"])}
        elif kind == "boolean":
            out[name] = {"kind": "boolean", "default": pspec["default"]}
        elif kind == "string":
            out[name] = {"kind": "string", "default": pspec["default"]}
        elif kind == "point":
            out[name] = {"kind": "point", "default": list(pspec["default"])}
        elif kind == "rect":
            out[name] = {"kind": "rect", "default": list(pspec["default"])}
        else:  # pragma: no cover - a spec bug, not a caller error
            raise EffectError(f"unknown parameter kind {kind!r} for {name!r}")
    return out
