"""Configurable limits for the health organ — no hard caps.

Every former hard cap in ``nomorals/health`` reads its value here, at
call time, from an ``NM_HEALTH_*`` environment knob. Convention (the
system-wide no-caps rule): ``0`` means **unlimited**. Where a finite
default remains it is a named *protective* default — it guards against
spam or runaway cost, it is documented below, and setting the knob to
``0`` removes it entirely. Invalid values (non-numeric, negative)
fall back to the documented default and are reported as such by
:func:`limits_report` — never silently treated as a different cap.

Knobs
-----
NM_HEALTH_MAX_PINGS_PER_DAY   default 1 (protective: proactive drift
                              pings must not spam; 0 = unlimited)
NM_HEALTH_FORM_MAX_FRAMES     default 3 (protective: each frame is a
                              vision-model call + disk; 0 = every
                              1fps frame of the video)
NM_HEALTH_MAX_FREEZES         default 0 = unlimited streak freezes held
NM_HEALTH_FAILURE_LEDGER_MAX  default 200 (protective: persisted ledger
                              must not grow without bound; 0 = unlimited)
NM_HEALTH_SQUAD_MAX           default 8 (protective: squads are small
                              groups by design; 0 = unlimited)
NM_HEALTH_SQUAD_MIN           default 3 (a squad is a group; 0/1 = solo ok)
NM_HEALTH_MEAL_MAX_QUESTIONS  default 2 (protective: photo-meal
                              follow-ups stay short; 0 = ask all)
NM_HEALTH_FORM_VISION         auto | injected | off (default auto for
                              the service/tool/CLI/chat-control path:
                              use the real Seer vision seam; injected =
                              only a caller-supplied callable; off =
                              never run vision). The legacy
                              ``expose.analyze_lifting_form`` keeps its
                              injected-only contract unless this knob
                              is set to ``auto`` explicitly.
NM_HEALTH_DB                  timeline DB path override (empty =
                              ~/.nomorals/health/timeline.db)
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "KNOBS",
    "max_pings_per_day",
    "form_max_frames",
    "max_freezes",
    "failure_ledger_max",
    "squad_max",
    "squad_min",
    "meal_max_questions",
    "form_vision_mode",
    "health_db_override",
    "limits_report",
    "render_limits",
]

#: knob -> (default, protective_reason or "" when unlimited by default)
KNOBS: dict[str, tuple[int, str]] = {
    "NM_HEALTH_MAX_PINGS_PER_DAY": (
        1, "protective: proactive pings must not spam"),
    "NM_HEALTH_FORM_MAX_FRAMES": (
        3, "protective: each frame is a vision call + disk"),
    "NM_HEALTH_MAX_FREEZES": (0, ""),
    "NM_HEALTH_FAILURE_LEDGER_MAX": (
        200, "protective: persisted ledger must not grow without bound"),
    "NM_HEALTH_SQUAD_MAX": (
        8, "protective: squads are small groups by design"),
    "NM_HEALTH_SQUAD_MIN": (3, "a squad is a group by definition"),
    "NM_HEALTH_MEAL_MAX_QUESTIONS": (
        2, "protective: photo-meal follow-ups stay short"),
}

_VISION_MODES = ("auto", "injected", "off")


def _knob(name: str) -> int:
    default, _ = KNOBS[name]
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def max_pings_per_day() -> int:
    """Drift pings per day; 0 = unlimited."""
    return _knob("NM_HEALTH_MAX_PINGS_PER_DAY")


def form_max_frames() -> int:
    """Frames sampled per form video; 0 = all 1fps frames."""
    return _knob("NM_HEALTH_FORM_MAX_FRAMES")


def max_freezes() -> int:
    """Streak freezes held at once; 0 = unlimited."""
    return _knob("NM_HEALTH_MAX_FREEZES")


def failure_ledger_max() -> int:
    """Failure-ledger ring size; 0 = unlimited."""
    return _knob("NM_HEALTH_FAILURE_LEDGER_MAX")


def squad_max() -> int:
    """Largest squad; 0 = unlimited."""
    return _knob("NM_HEALTH_SQUAD_MAX")


def squad_min() -> int:
    """Smallest squad (0/1 both mean a solo squad is allowed)."""
    return _knob("NM_HEALTH_SQUAD_MIN")


def meal_max_questions() -> int:
    """Photo-meal follow-up questions; 0 = ask every applicable one."""
    return _knob("NM_HEALTH_MEAL_MAX_QUESTIONS")


def form_vision_mode() -> str:
    """auto | injected | off — how form analysis gets its vision."""
    raw = os.environ.get("NM_HEALTH_FORM_VISION", "").strip().lower()
    return raw if raw in _VISION_MODES else "auto"


def form_vision_explicit() -> bool:
    """True when the operator set NM_HEALTH_FORM_VISION themselves."""
    return os.environ.get("NM_HEALTH_FORM_VISION", "").strip().lower() \
        in _VISION_MODES


def health_db_override() -> str:
    return os.environ.get("NM_HEALTH_DB", "").strip()


def limits_report() -> dict[str, Any]:
    """Machine-readable cap table: knob, effective, default, source."""
    rows = []
    for name, (default, reason) in KNOBS.items():
        raw = os.environ.get(name, "").strip()
        effective = _knob(name)
        if not raw:
            source = "default"
        elif raw.lstrip("-").isdigit() and int(raw) >= 0:
            source = "env"
        else:
            source = f"env invalid ({raw!r}) — default used"
        rows.append({
            "knob": name, "effective": effective,
            "effective_label": "unlimited" if effective == 0
                               and name != "NM_HEALTH_SQUAD_MIN"
                               else str(effective),
            "default": default, "source": source, "reason": reason,
        })
    return {
        "ok": True,
        "caps": rows,
        "form_vision": form_vision_mode(),
        "form_vision_knob": "NM_HEALTH_FORM_VISION",
        "db_override": health_db_override() or None,
        "note": "0 = unlimited for every cap knob.",
    }


def render_limits() -> str:
    """Designed caps surface; each knob individually copyable."""
    lines = ["╭─ 🩺 HEALTH CAPS ─────────────────",
             "│ 0 = unlimited · set via environment"]
    for row in limits_report()["caps"]:
        reason = f" — {row['reason']}" if row["reason"] else ""
        lines.append(
            f"│ <code>{row['knob']}={row['effective']}</code>"
            f" ({row['effective_label']}, {row['source']}){reason}")
    lines.append(
        f"│ <code>NM_HEALTH_FORM_VISION={form_vision_mode()}</code>"
        " (auto|injected|off)")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)
