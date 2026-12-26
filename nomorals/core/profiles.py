"""Central profile-gated tuning values (wave: profile-gating).

Every hardcoded limit in the codebase should read from here instead of
being a magic number. Profiles:

- ``termux`` / ``mobile`` / ``embedded`` — lean: phone-safe defaults
- ``laptop`` / ``pc`` / ``vps`` — balanced defaults
- ``workstation`` — full capability

Detection reuses :mod:`nomorals.core.profile` (``detect_profile``), which
already handles Termux/Android heuristics. ``NM_PROFILE`` env var pins
a profile explicitly (overrides detection).

Single source of truth (system-profile reconciliation, 2026-12-13):
this module is the *tuning-value facade* only — it never detects
anything itself. The detected environment kind lives in exactly one
place, :mod:`nomorals.core.profile`; :mod:`nomorals.system_profile`
assembles that detection with the other sensors into the live system
profile. There is no third profile system: a caller that needs "what
kind of machine is this" asks ``core.profile``, a caller that needs
"what knobs follow from that kind" asks here, and a caller that
needs the whole machine asks ``system_profile``.

Usage::

    from nomorals.core.profiles import get_profile, profile_value

    prof = get_profile()               # dict of tuning values
    ctx = profile_value("ctx_size")    # single value, current profile
"""
from __future__ import annotations

import os
from typing import Any

from .profile import detect_profile

__all__ = ["PROFILES", "get_profile", "get_profile_kind", "profile_value",
           "describe_profile", "format_profile", "KNOWN_PROFILE_NAMES",
           "gpu_info", "gpu_up", "gpu_up_reason", "antivirus_info"]

#: profile name → tuning values. ``threads: 0`` means auto-detect all cores.
PROFILES: dict[str, dict[str, Any]] = {
    "termux": {
        "ctx_size": 2048,
        "threads": 4,
        "step_budget": 10,
        "max_parallel": 4,
        "obs_chars": 2000,
        "max_tools_in_prompt": 40,
        "max_moves": 50,
        "daily_delivery_cap": 3,
        "research_workers": 2,
        "max_results": 6,
        "fetch_top": 2,
        "history_turns": 6,
        "idle_timeout": 60.0,
        "tick_seconds": 300.0,
        "max_tokens": 1024,
        "assist_max_inflight": 2,
        "summary_chars": 2000,
        "detail_chars": 2000,
        "plan_chars": 500,
        "lesson_chars": 300,
        "max_lessons": 8,
        "vision_native_max_px": 400_000,  # native CV pixel budget
    },
    "laptop": {
        "ctx_size": 4096,
        "threads": 8,
        "step_budget": 15,
        "max_parallel": 8,
        "obs_chars": 4000,
        "max_tools_in_prompt": 60,
        "max_moves": 100,
        "daily_delivery_cap": 5,
        "research_workers": 3,
        "max_results": 10,
        "fetch_top": 3,
        "history_turns": 10,
        "idle_timeout": 120.0,
        "tick_seconds": 180.0,
        "max_tokens": 2048,
        "assist_max_inflight": 4,
        "summary_chars": 4000,
        "detail_chars": 4000,
        "plan_chars": 1000,
        "lesson_chars": 500,
        "max_lessons": 12,
        "vision_native_max_px": 1_500_000,
    },
    "workstation": {
        "ctx_size": 8192,
        "threads": 0,  # 0 = auto-detect all cores
        "step_budget": 25,
        "max_parallel": 16,
        "obs_chars": 8000,
        "max_tools_in_prompt": 80,
        "max_moves": 200,
        "daily_delivery_cap": 10,
        "research_workers": 5,
        "max_results": 15,
        "fetch_top": 5,
        "history_turns": 15,
        "idle_timeout": 300.0,
        "tick_seconds": 120.0,
        "max_tokens": 4096,
        "assist_max_inflight": 8,
        "summary_chars": 8000,
        "detail_chars": 8000,
        "plan_chars": 2000,
        "lesson_chars": 800,
        "max_lessons": 16,
        "vision_native_max_px": 4_000_000,
    },
}

#: detected kind → PROFILES key. ``mobile``/``embedded`` are lean like
#: termux; ``pc``/``vps`` are balanced like laptop.
_KIND_MAP: dict[str, str] = {
    "termux": "termux",
    "mobile": "termux",
    "embedded": "termux",
    "pc": "laptop",
    "laptop": "laptop",
    "vps": "laptop",
    "workstation": "workstation",
}

KNOWN_PROFILE_NAMES: list[str] = sorted(set(_KIND_MAP.values()))


def get_profile_kind(pinned: str = "") -> str:
    """Current profile key (``termux`` | ``laptop`` | ``workstation``).

    Precedence: explicit ``pinned`` argument (e.g. the configured
    ``runtime.profile``) → ``NM_PROFILE`` env var → Termux ``PREFIX``
    heuristic → :func:`nomorals.core.profile.detect_profile`.
    """
    for candidate, source in ((pinned, "argument"),
                              (os.environ.get("NM_PROFILE") or "", "NM_PROFILE")):
        key = (candidate or "").strip().lower()
        if key in PROFILES:
            return key
        if key in _KIND_MAP:
            return _KIND_MAP[key]
        # Unknown pin values are ignored here (not silently adopted);
        # detect_profile() below is the fallback.
    # Fast Termux check before the heavier detection.
    try:
        if os.environ.get("PREFIX", "").startswith("/data/data/com.termux"):
            return "termux"
    except Exception:  # noqa: BLE001 - detection is best-effort
        pass
    try:
        detected = detect_profile().kind
    except Exception:  # noqa: BLE001
        detected = "pc"
    return _KIND_MAP.get(detected, "laptop")


def describe_profile(pinned: str = "") -> dict[str, Any]:
    """Full introspection for ``nm profile``: the effective kind, where the
    pin came from, the detected environment, and the tuning values."""
    from .profile import detect_cloud

    env_pinned = (os.environ.get("NM_PROFILE") or "").strip().lower()
    if (pinned or "").strip():
        source = "argument"
    elif env_pinned:
        source = "NM_PROFILE"
    else:
        source = "detection"
    kind = get_profile_kind(pinned=pinned)
    try:
        detected = detect_profile()
        env_info: dict[str, Any] = detected.to_dict()
    except Exception:  # noqa: BLE001
        env_info = {}
    return {
        "kind": kind,
        "pin_source": source,
        "cloud": env_info.get("cloud") or detect_cloud(),
        "gpu": env_info.get("gpu") or {},
        "antivirus": env_info.get("antivirus") or {},
        "environment": env_info,
        "values": get_profile(kind),
        "known_kinds": KNOWN_PROFILE_NAMES,
    }


def gpu_info() -> dict[str, Any]:
    """Current GPU capability as a plain dict (see :mod:`nomorals.core.gpu`).

    The profile layer's one import point for "is there a GPU path" —
    organs ask here instead of probing torch/nvidia-smi themselves.
    """
    from .gpu import detect_gpu

    return detect_gpu().to_dict()


def gpu_up(family: str) -> bool:
    """True when ``family`` should run on the GPU on this box.

    ``seeing`` / ``speaking`` / ``generating`` / ``training`` are GPU
    work when a GPU path exists (local or attested-forwarded) *and*
    its VRAM meets the family's floor (``core.gpu.GPU_FAMILY_FLOORS``);
    ``text`` never is. A GPU whose VRAM is unknown — an unattested
    forwarded endpoint — clears no floor. The activation seam — organs
    route through here. See :func:`gpu_up_reason` for the refusal.
    """
    from .gpu import gpu_up as _gpu_up

    return _gpu_up(family)


def gpu_up_reason(family: str) -> str:
    """Why ``family`` is (not) GPU-up on this box — "" when up, else
    the refusal reason naming the floor and the measured VRAM (see
    :func:`nomorals.core.gpu.gpu_up_reason`). The profile layer's
    passthrough for the activation seam's reason.
    """
    from .gpu import gpu_up_reason as _gpu_up_reason

    return _gpu_up_reason(family)


def antivirus_info() -> dict[str, Any]:
    """Current antivirus capability as a plain dict (see
    :mod:`nomorals.core.antivirus`).

    The profile layer's one import point for "which engines exist
    here" — organs ask here instead of probing MpCmdRun/clamscan
    themselves.
    """
    from .antivirus import detect_antivirus

    return detect_antivirus().to_dict()


def get_profile(kind: str = "") -> dict[str, Any]:
    """Tuning values for ``kind`` (or the current profile when empty).

    Returns a copy — mutate freely, it won't affect other callers.
    """
    key = (kind or "").strip().lower()
    if not key:
        key = get_profile_kind()
    key = _KIND_MAP.get(key, key)
    return dict(PROFILES.get(key, PROFILES["laptop"]))


def profile_value(name: str, default: Any = None, kind: str = "") -> Any:
    """Single tuning value for the current profile."""
    return get_profile(kind).get(name, default)


def format_profile(pinned: str = "", *, color: bool | None = None,
                   theme: Any = None) -> str:
    """Styled text rendering of :func:`describe_profile` for ``nm profile``."""
    from .style import header, kv_lines, paint, supports_color

    if color is None:
        color = supports_color()
    info = describe_profile(pinned=pinned)
    lines = [header(f"profile: {info['kind']}", theme, color=color), ""]
    lines.append(paint(f"pin source: {info['pin_source']}   "
                       f"cloud: {info['cloud']}", "muted", theme, color=color))
    gpu = info.get("gpu") or {}
    lines.append(paint(f"gpu: {gpu.get('detail') or 'no GPU detected'}",
                       "muted", theme, color=color))
    av = info.get("antivirus") or {}
    lines.append(paint(
        f"antivirus: {av.get('detail') or 'no engine detected'}",
        "muted", theme, color=color))
    lines.append("")
    lines.append(paint("TUNING VALUES", "label", theme, color=color))
    lines.extend(kv_lines({k: v for k, v in info["values"].items()},
                          theme, color=color))
    lines.append("")
    lines.append(paint(f"known kinds: {', '.join(info['known_kinds'])}",
                       "muted", theme, color=color))
    return "\n".join(lines).rstrip()
