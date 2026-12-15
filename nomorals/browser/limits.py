"""Browser limits: every cap configurable, unlimited by default.

Standing rule (owner, 2026-12-11): no hard caps in NoMorals 2.0 —
any limit that remains must be user-configurable with **unlimited as
the default**. Browsers especially: "the system must be able to spawn
many browsers at once, not limited to one, two or three".

Every knob here follows one contract:

* unset / empty / ``0`` / ``unlimited`` / ``none`` / ``off`` → ``0``
  meaning **unlimited** (the default);
* a positive number → that cap, and surfaces name it when it bites;
* garbage → unlimited, never a crash and never a silent finite cap
  (the bad value is reported by :func:`caps_report`).

Attempt limits that are really *algorithms* (captcha solver rounds)
keep a finite default because an unbounded retry loop against a
challenge wall is a hang, not freedom — but they are still
configurable, and ``0`` still means unlimited for the owner who
wants it. Those are marked ``attempt`` in the registry.

Env keys are registered ``direct:`` in ``core/config.py`` so the
config audit accounts for them.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "LIMITS",
    "limit",
    "limit_or",
    "caps_report",
    "format_caps",
]

_UNLIMITED_WORDS = {"", "0", "unlimited", "none", "off", "inf", "infinity", "-1"}

#: name -> (env key, finite default or 0 for unlimited, kind, blurb)
#: kind: "cap" (unlimited default) | "attempt" (finite default, still
#: configurable, 0 = unlimited) | "protective" (finite default guards
#: a resource; configurable, 0 = unlimited).
LIMITS: dict[str, tuple[str, float, str, str]] = {
    # Concurrency — the headline: many browsers, no hard cap.
    "concurrency_global": (
        "NM_BROWSER_CONCURRENCY_GLOBAL", 0, "cap",
        "concurrent browser acquisitions overall"),
    "concurrency_per_domain": (
        "NM_BROWSER_CONCURRENCY_PER_DOMAIN", 0, "cap",
        "concurrent acquisitions against one host (politeness)"),
    # Sessions / tabs / downloads.
    "sessions": (
        "NM_BROWSER_MAX_SESSIONS", 0, "cap",
        "live browser sessions per service"),
    "tabs_per_session": (
        "NM_BROWSER_MAX_TABS_PER_SESSION", 0, "cap",
        "live tabs per session"),
    "downloads_kept": (
        "NM_BROWSER_DOWNLOADS_KEPT", 0, "cap",
        "download registry records kept"),
    "history_per_tab": (
        "NM_BROWSER_HISTORY_PER_TAB", 0, "cap",
        "navigation history entries kept per tab"),
    # Snapshot receipts.
    "snapshot_assets": (
        "NM_BROWSER_SNAPSHOT_MAX_ASSETS", 0, "cap",
        "assets bundled per page snapshot"),
    "snapshot_asset_bytes": (
        "NM_BROWSER_SNAPSHOT_MAX_ASSET_BYTES", 0, "cap",
        "bytes per snapshot asset"),
    "snapshot_total_bytes": (
        "NM_BROWSER_SNAPSHOT_MAX_TOTAL_BYTES", 0, "cap",
        "total asset bytes per snapshot"),
    "snapshot_retention_days": (
        "NM_BROWSER_SNAPSHOT_RETENTION_DAYS", 0, "cap",
        "snapshot retention days (0 = keep forever; store setting "
        "still applies when set there)"),
    # Navigator observation shaping.
    "navigator_nodes": (
        "NM_BROWSER_NAVIGATOR_MAX_NODES", 200, "protective",
        "nodes in a navigator observation"),
    "dom_scroll_rounds": (
        "NM_BROWSER_DOM_SCROLL_ROUNDS", 5, "attempt",
        "scroll-reveal rounds in a dom-driver observe (0 = the "
        "default 5 rounds)"),
    "navigator_chars": (
        "NM_BROWSER_NAVIGATOR_MAX_CHARS", 8000, "protective",
        "chars in a navigator observation"),
    # Failure ledger / daemon buffers.
    "failures_kept": (
        "NM_BROWSER_FAILURES_KEPT", 0, "cap",
        "browser failure-ledger entries kept"),
    "daemon_buffered_events": (
        "NM_BROWSER_DAEMON_BUFFERED_EVENTS", 0, "cap",
        "daemon events buffered for republish"),
    "daemon_frame_bytes": (
        "NM_BROWSER_DAEMON_MAX_FRAME_BYTES", 256*1024*1024, "protective",
        "max daemon IPC frame bytes (0 = unlimited)"),
    # Solver attempt limits (algorithms, finite default).
    "click_grid_rounds": (
        "NM_BROWSER_CLICK_GRID_ROUNDS", 3, "attempt",
        "click-captcha grid rounds before giving up"),
    "slider_drags": (
        "NM_BROWSER_SLIDER_DRAGS", 2, "attempt",
        "slider-captcha drags per challenge"),
    "task_steps": (
        "NM_BROWSER_MAX_TASK_STEPS", 0, "cap",
        "steps in one browser task program"),
    "agent_steps": (
        "NM_BROWSER_AGENT_MAX_STEPS", 0, "cap",
        "steps in one browser agent run (goal/cancel still stop it)"),
    "gate_rounds": (
        "NM_BROWSER_GATE_ROUNDS", 3, "attempt",
        "cookie/consent gate-clearing rounds"),
    "decider_elements": (
        "NM_BROWSER_DECIDER_MAX_ELEMENTS", 40, "protective",
        "elements shown to the LLM decider"),
    "decider_history": (
        "NM_BROWSER_DECIDER_MAX_HISTORY", 10, "protective",
        "history entries shown to the LLM decider"),
    "liveview_shots": (
        "NM_BROWSER_LIVEVIEW_MAX_SHOTS", 25, "protective",
        "live-view screenshots per attach"),
    "ring_console": (
        "NM_BROWSER_RING_CONSOLE", 300, "protective",
        "console entries kept per rendered tab"),
    "ring_network": (
        "NM_BROWSER_RING_NETWORK", 500, "protective",
        "network entries kept per rendered tab"),
    "ring_dialogs": (
        "NM_BROWSER_RING_DIALOGS", 50, "protective",
        "dialog entries kept per rendered tab"),
    "snapshot_chars": (
        "NM_BROWSER_SNAPSHOT_MAX_CHARS", 60000, "protective",
        "chars in a rendered-tab accessibility snapshot"),
    "recipe_wait_s": (
        "NM_BROWSER_RECIPE_MAX_WAIT_S", 30.0, "attempt",
        "max wait seconds for one recipe step"),
    "proxy_stale_after_s": (
        "NM_BROWSER_PROXY_STALE_AFTER_S", 1800.0, "cap",
        "seconds before a proxy check is stale (0 = never stale)"),
}


def _parse(raw: str | None) -> float | None:
    """Parse an env value; None = unset/garbage (caller decides)."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text in _UNLIMITED_WORDS:
        return 0.0
    try:
        value = float(text)
    except ValueError:
        return None
    return value if value > 0 else 0.0


def limit(name: str) -> float:
    """Effective limit: 0 = unlimited. Unknown name raises (a typo'd
    knob must not silently become unlimited-or-capped)."""
    env_key, default, _kind, _blurb = LIMITS[name]
    parsed = _parse(os.environ.get(env_key))
    if parsed is None:
        # Unset or garbage: the registered default. Garbage is
        # surfaced by caps_report, never silently finite-capped
        # beyond the documented default.
        return float(default)
    return parsed


def limit_or(name: str, fallback: float) -> float:
    """Effective limit, but when unlimited return ``fallback``.

    For call sites that need a concrete number for an algorithm
    (e.g. a semaphore size) while honouring an explicit owner cap.
    """
    value = limit(name)
    return float(fallback) if value == 0 else value


def caps_report() -> dict[str, Any]:
    """Every knob: env key, raw value, effective value, kind.

    ``effective: 0`` renders as unlimited. A garbage raw value is
    flagged ``invalid: True`` with the default that took over.
    """
    rows: dict[str, Any] = {}
    for name, (env_key, default, kind, blurb) in LIMITS.items():
        raw = os.environ.get(env_key)
        parsed = _parse(raw)
        invalid = raw is not None and parsed is None
        rows[name] = {
            "env": env_key,
            "raw": raw,
            "effective": float(default) if parsed is None else parsed,
            "unlimited": (float(default) if parsed is None else parsed) == 0,
            "default": float(default),
            "kind": kind,
            "invalid": invalid,
            "blurb": blurb,
        }
    return rows


def format_caps(report: dict[str, Any] | None = None) -> str:
    """Human lines for chat/CLI; copyable env keys, honest values."""
    report = report if report is not None else caps_report()
    lines = []
    for name, row in report.items():
        eff = ("unlimited" if row["unlimited"]
               else f"{row['effective']:,.0f}"
               if float(row["effective"]).is_integer()
               else f"{row['effective']:g}")
        note = ""
        if row["invalid"]:
            note = f"  ⚠ {row['env']}={row['raw']!r} invalid — default used"
        elif row["raw"] is not None:
            note = f"  (set via {row['env']})"
        lines.append(f"• {name}: {eff} — {row['blurb']}{note}")
    return "\n".join(lines)


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The knobs above were already env-driven; registering the specs here
# makes them visible in the caps-status view (/core caps, nm core
# caps). ``cap`` kind defaults to unlimited (0); ``attempt`` and
# ``protective`` kinds keep their finite defaults and register as
# protective — still settable to 0 = unlimited.
for _name, (_env, _default, _kind, _blurb) in LIMITS.items():
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="browser", what=_blurb,
                  protective=_kind in ("attempt", "protective"))
del _name, _env, _default, _kind, _blurb, _register_cap
