"""Agent limits: every budget default configurable, unlimited by default.

Standing rule (owner, 2026-12-11): no hard caps in NoMorals 2.0 — any
limit that remains must be user-configurable with **unlimited as the
default**. The agent budget (``nomorals/agents/base.py``) used to bake
its defaults in as literals — wall 3600s, 2M tokens, 256 children, and
a $10 cost ceiling (H-10) with no env knob at all — so the owner could
not change them without editing code, and the $10 ceiling was not even
visible in the caps-status view. Every default here follows one contract:

* unset / empty / ``0`` / ``unlimited`` / ``none`` / ``off`` → ``0``
  meaning **unlimited** (the default);
* a positive number → that default, and enforcement sites name it
  when it bites;
* garbage → unlimited, never a crash and never a silent finite cap
  (the bad value is reported by :func:`caps_report`).

Values are read from the environment **at call time** (never cached
at import), so an owner knob takes effect without a restart and tests
can flip it with monkeypatch — the same convention as
``nomorals/core/limits.py`` and the other per-area limits modules
(books, browser, commerce, connectors).

Note on the old H-10 rationale: the $10 default existed so a runaway
agent that never charged itself could not run up an unbounded bill.
That guard is still available — set ``NM_AGENTS_DEFAULT_COST_USD`` to
any positive number and it bites exactly as before — but it is now
opt-in, not the default, per the owner's standing rule. The other
runaway guards are unchanged: a finite parent budget still halves
down the spawn chain (``Budget.child_budget``), and cancellation,
deadlines set explicitly, and the LLM router's own budgets still apply.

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

#: name -> (env key, default (0 = unlimited), kind, blurb)
#: kind: "cap" (unlimited default). All four agent-budget defaults are
#: "cap": the owner's rule makes unlimited the default, and the env
#: knob is how a finite default is opted back in.
LIMITS: dict[str, tuple[str, float, str, str]] = {
    "default_cost_usd": (
        "NM_AGENTS_DEFAULT_COST_USD", 0, "cap",
        "default per-agent cost ceiling in USD (0 = unlimited)"),
    "default_wall_s": (
        "NM_AGENTS_DEFAULT_WALL_S", 0, "cap",
        "default per-agent wall-clock budget in seconds (0 = unlimited)"),
    "default_tokens": (
        "NM_AGENTS_DEFAULT_TOKENS", 0, "cap",
        "default per-agent token budget (0 = unlimited)"),
    "default_children": (
        "NM_AGENTS_DEFAULT_CHILDREN", 0, "cap",
        "default per-agent child-spawn budget (0 = unlimited)"),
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
    while honouring an explicit owner cap.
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


# ── central cap registry (hard-cap sweep, slice 13 pattern) ──────────
# The knobs above are env-driven; registering the specs here makes
# them visible in the caps-status view (/core caps, nm core caps).
for _name, (_env, _default, _kind, _blurb) in LIMITS.items():
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="agents", what=_blurb,
                  protective=False)
del _name, _env, _default, _kind, _blurb, _register_cap


# ── scheduler caps (caps sweep, slice 21) ────────────────────────────
# The ``NM_SCHEDULER_*`` knobs that are genuine caps/floors with
# 0 = unlimited (or 0 = no floor), read in ``agents/scheduler.py``
# (the canonical engine) and ``scheduler/scheduler.py`` (the unified
# scheduler, same keys). Registration only — call sites keep their own
# resolution, so behaviour is unchanged. 0 semantics verified per key
# at the enforcement point:
# * MIN_INTERVAL_S (``agents/scheduler.py:672``): ``floor > 0`` guard,
#   0 lifts the floor; protective (busy-loop floor, TRIGGER_POLL_MIN_S
#   precedent).
# * RESULT_LIMIT (``agents/scheduler.py:1325`` / ``scheduler.py:3994``):
#   ``limit > 0`` guard; protective (stored-result storage bound).
# * MIN_TICK_S (``agents/scheduler.py:1067``): ``max(min_tick_s, …)``;
#   protective (tick-rate floor).
# * MIN_WALL_S (``agents/scheduler.py:1084``): ``max(min_wall_s, …)``.
# * RETRY_DELAY_FLOOR_S (``agents/scheduler.py:1990,2408``):
#   ``max(floor, delay)``.
# * MAX_INTERVAL_S (``agents/scheduler.py:2516``): ``ceiling > 0`` guard.
# * RUN_HISTORY_LIMIT (``agents/scheduler.py:4032,4052``): 0 skips the
#   trim (keep all); protective (run-history storage bound).
# Deliberately NOT here (see docs/CAPS_SWEEP_SLICE21.md): CLAIM_STALE_S
# / MISSED_GRACE_S (staleness/grace thresholds), REDELIVER_S / TICK_S
# (cadences), DETACHED_CAP / DUE_BATCH (no single numeric default —
# profile-adapted when unset), MAX_CONCURRENT (parallelism count,
# ``max(1, …)``), WALL_S (0 is clamped by MIN_WALL_S, not unlimited),
# ENABLED (boolean), TOOL_GRANT_MODE (mode string).
SCHEDULER_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_SCHEDULER_MIN_INTERVAL_S", 10.0, "minimum schedule interval in seconds (0 = no floor)", True),
    ("NM_SCHEDULER_RESULT_LIMIT", 2000, "most chars kept per stored job result (0 = unlimited)", True),
    ("NM_SCHEDULER_MIN_TICK_S", 5.0, "minimum tick period in seconds (0 = no floor)", True),
    (
        "NM_SCHEDULER_MIN_WALL_S",
        10.0,
        "minimum per-execution wall-clock budget in seconds (0 = no floor)",
        False,
    ),
    ("NM_SCHEDULER_RETRY_DELAY_FLOOR_S", 10.0, "minimum retry delay in seconds (0 = no floor)", False),
    ("NM_SCHEDULER_MAX_INTERVAL_S", 0.0, "maximum set_interval in seconds (0 = unlimited)", False),
    ("NM_SCHEDULER_RUN_HISTORY_LIMIT", 200, "most run-history rows kept per job (0 = keep all)", True),
)

for _env, _default, _what, _protective in SCHEDULER_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="scheduler", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
