"""Configurable limits for the visuals organ — no hard caps.

Every former hard cap in this package is an ``NM_VISUALS_*``
environment knob. For cap-shaped knobs ``0`` means unlimited and
``0`` is the default: the owner opts INTO a limit, never out of
one. Aesthetic/physics defaults (flight speed, idle threshold,
annotation timeout) keep their tuned values but are equally
overridable, and ``0`` disables the ones that can be disabled
(annotation timeout ``0`` = never expires; flight min-duration
``0`` = no floor).

Invalid or negative values never silently become a cap: they are
reported by :func:`visuals_limits` under ``invalid`` and treated
as the default.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = ["default_3d_engine", "env_float", "env_int",
           "visuals_limits", "LIMIT_SPECS"]

#: The headless 3D engines. ``software`` is the deterministic,
#: offline rasterizer; ``chromium`` screenshots the live three.js
#: page in headless Chromium for fidelity.
ENGINES_3D = ("software", "chromium")


def default_3d_engine() -> str:
    """The default headless 3D engine (``NM_VISUALS_3D_ENGINE``).

    Unknown values fall back to ``software`` — the deterministic
    rung — and the fallback is reported by
    :func:`visuals_limits` under ``invalid`` when the env value
    is set but unknown.
    """
    value = (os.environ.get("NM_VISUALS_3D_ENGINE") or "").strip().lower()
    if not value:
        return "software"
    return value if value in ENGINES_3D else "software"

#: (env var, default, kind, meaning). kind: "cap" (0=unlimited),
#: "value" (tuned default, overridable), "offable" (0 disables).
LIMIT_SPECS: tuple[tuple[str, float, str, str], ...] = (
    ("NM_VISUALS_BRIDGE_MAX_BODY_BYTES", 0, "cap",
     "bridge request body cap in bytes (was hard 1 MiB)"),
    ("NM_VISUALS_BRIDGE_RATE_REQUESTS", 0, "cap",
     "bridge per-IP requests per window (was hard 600)"),
    ("NM_VISUALS_BRIDGE_RATE_WINDOW_S", 60.0, "value",
     "bridge rate window seconds (0 = all-time window)"),
    ("NM_VISUALS_BRIDGE_PORT", 18723, "value",
     "bridge listen port on 127.0.0.1"),
    ("NM_VISUALS_FLIGHT_MAX_DURATION_S", 0, "cap",
     "cursor flight duration ceiling seconds (was hard 1.4)"),
    ("NM_VISUALS_FLIGHT_MIN_DURATION_S", 0.6, "offable",
     "cursor flight duration floor seconds (0 = no floor)"),
    ("NM_VISUALS_FLIGHT_SPEED_PX_PER_S", 800.0, "value",
     "cursor flight speed, pixels per second"),
    ("NM_VISUALS_FLIGHT_MAX_ARC_PX", 0, "cap",
     "cursor flight arc lift ceiling px (was hard 80)"),
    ("NM_VISUALS_FLIGHT_ARC_FRACTION", 0.2, "value",
     "cursor flight arc lift as a fraction of distance"),
    ("NM_VISUALS_CODEGRAPH_LIMIT", 0, "cap",
     "callers/callees per symbol per depth level (was hard 20)"),
    ("NM_VISUALS_CODEGRAPH_DEPTH", 1, "offable",
     "call-graph BFS depth (0 = until the graph is exhausted)"),
    ("NM_VISUALS_ANNOTATION_TIMEOUT_MS", 5000, "offable",
     "default annotation lifetime ms (0 = never expires)"),
    ("NM_VISUALS_IDLE_SECONDS", 3.0, "value",
     "idle-breakpoint threshold seconds"),
    ("NM_VISUALS_SLUG_MAX_CHARS", 0, "cap",
     "rendered filename slug length (was hard 40)"),
    ("NM_VISUALS_LABEL_MAX_CHARS", 0, "cap",
     "dossier label truncation length (was hard 48)"),
    ("NM_VISUALS_3D_MAX_PIXELS", 0, "cap",
     "software 3D render pixel cap (0 = unlimited)"),
    ("NM_VISUALS_3D_SEGMENTS", 24, "value",
     "software 3D sphere tessellation segments"),
    ("NM_VISUALS_3D_CHROMIUM_BUDGET_MS", 8000, "value",
     "headless-Chromium 3D virtual-time budget ms"),
    ("NM_VISUALS_3D_CHROMIUM_TIMEOUT_S", 120, "value",
     "headless-Chromium 3D screenshot timeout seconds"),
)


def _raw(name: str) -> tuple[float | None, bool]:
    """(parsed value or None when unset, invalid flag)."""
    text = os.environ.get(name)
    if text is None or not str(text).strip():
        return None, False
    try:
        value = float(str(text).strip())
    except ValueError:
        return None, True
    if value < 0:
        return None, True
    return value, False


def env_float(name: str, default: float) -> float:
    value, invalid = _raw(name)
    return float(default) if value is None or invalid else value


def env_int(name: str, default: int) -> int:
    value, invalid = _raw(name)
    return int(default) if value is None or invalid else int(value)


def visuals_limits() -> dict[str, Any]:
    """Every knob, its effective value, and whether it caps anything."""
    knobs: dict[str, Any] = {}
    invalid: list[str] = []
    for name, default, kind, meaning in LIMIT_SPECS:
        value, bad = _raw(name)
        if bad:
            invalid.append(name)
        effective = float(default) if value is None else value
        knobs[name] = {
            "value": effective,
            "default": float(default),
            "kind": kind,
            "unlimited": kind == "cap" and effective == 0,
            "meaning": meaning,
            "source": "env" if value is not None else "default",
        }
    engine = (os.environ.get("NM_VISUALS_3D_ENGINE") or "").strip().lower()
    if engine and engine not in ENGINES_3D:
        invalid.append("NM_VISUALS_3D_ENGINE")
    knobs["NM_VISUALS_3D_ENGINE"] = {
        "value": default_3d_engine(),
        "default": "software",
        "kind": "value",
        "unlimited": False,
        "meaning": "default headless 3D engine: software "
                   "(deterministic, offline) or chromium (fidelity)",
        "source": "env" if engine else "default",
    }
    return {"knobs": knobs, "invalid": invalid,
            "capped": [n for n, k in knobs.items()
                       if k["kind"] == "cap"
                       and isinstance(k["value"], (int, float))
                       and k["value"] > 0]}


# ── caps registry (hard-cap sweep, slice 20) ─────────────────────────
# Every LIMIT_SPECS entry that is a cap/floor/value with a defined
# 0 meaning, registered so ``/core caps`` lists it. Registration
# only — env_float()/env_int() keep their own reads, so behaviour is
# unchanged. Defaults are read off LIMIT_SPECS; ``NM_VISUALS_CODEGRAPH_DEPTH``
# is protective (0 = exhaust the whole call graph).
#
# Deliberately NOT here (see docs/CAPS_SWEEP_SLICE20.md):
# - ``NM_VISUALS_BRIDGE_PORT`` (18723) — a listen port, not a cap.
# - ``NM_VISUALS_FLIGHT_ARC_FRACTION`` (0.2) — an arc-lift ratio;
#   0 means a flat flight, not unlimited.
# - ``NM_VISUALS_IDLE_SECONDS`` (3.0) — an idle-detection threshold;
#   0 means "idle immediately", not unlimited/disabled.
_VISUALS_CAP_EXCLUDED = (
    "NM_VISUALS_BRIDGE_PORT",
    "NM_VISUALS_FLIGHT_ARC_FRACTION",
    "NM_VISUALS_IDLE_SECONDS",
)

from ..core.limits import register_cap as _register_cap

for _env, _default, _kind, _meaning in LIMIT_SPECS:
    if _env in _VISUALS_CAP_EXCLUDED:
        continue
    _register_cap(_env, _default, area="visuals", what=_meaning,
                  protective=(_env == "NM_VISUALS_CODEGRAPH_DEPTH"))
del _env, _default, _kind, _meaning, _register_cap, _VISUALS_CAP_EXCLUDED
