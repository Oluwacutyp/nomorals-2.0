"""Env-configurable limits for the finance package (census #14).

Two families, deliberately distinct:

* ``*_MAX`` / ``*_SHOWN`` / ``*_CHARS`` caps — a hard ceiling on how
  much a surface returns or shows.  Unset, ``0``, negative, or
  unparseable means **unlimited** (the pre-census behaviour of
  silently clamping e.g. ``finance_search`` to 100 is gone).  Set a
  positive value to re-impose a ceiling.
* ``*_WINDOW_DAYS`` analysis windows — how far back a detector looks.
  Unset keeps the legacy default window (recurring detection over
  all history would change its meaning); ``0`` means *all history*;
  a positive value is that many days.

Domain rules are NOT limits and stay put: user-issued mandate caps,
the trading desk's :class:`RiskPolicy`, the guard's 0-100 score
scale, and broker volume min/max/step.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "env_max",
    "env_cap_or_default",
    "env_window_days",
    "apply_max",
    "effective_limit",
    "clamp_window",
    "truncate_detail",
    "cap_status",
    "CAP_KNOBS",
    "WINDOW_KNOBS",
]

#: cap knob -> (env var, what it ceilings)
CAP_KNOBS: dict[str, tuple[str, str]] = {
    "search_max": ("NM_FINANCE_SEARCH_MAX",
                   "ledger/finance_search results returned"),
    "window_max_days": ("NM_FINANCE_WINDOW_MAX_DAYS",
                        "insights/subscriptions-upcoming window (days)"),
    "top_n": ("NM_FINANCE_TOP_N",
              "top categories/merchants listed (digest, insights)"),
    "errors_shown": ("NM_FINANCE_ERRORS_SHOWN",
                     "CSV import errors listed"),
    "detail_max_chars": ("NM_FINANCE_DETAIL_MAX_CHARS",
                         "error/detail text truncated in results"),
    "merchant_max_chars": ("NM_FINANCE_MERCHANT_MAX_CHARS",
                           "merchant name extracted from a note"),
    "journal_max": ("NM_FINANCE_JOURNAL_MAX",
                    "trading journal records read for stats/history"),
    "alert_budget_pct_max": ("NM_FINANCE_ALERT_BUDGET_PCT_MAX",
                             "largest budget_pct alert threshold (fraction)"),
    "alert_bill_due_max_days": ("NM_FINANCE_ALERT_BILL_DUE_MAX_DAYS",
                                "largest bill_due alert threshold (days)"),
}

#: Validation ceilings keep their legacy default when unset (they
#: catch unit mistakes, e.g. budget_pct=80 meaning 80%); 0 removes.
_VALIDATION_DEFAULTS = {
    "alert_budget_pct_max": 5.0,
    "alert_bill_due_max_days": 90.0,
}

#: window knob -> (env var, legacy default days, what it windows)
WINDOW_KNOBS: dict[str, tuple[str, int, str]] = {
    "recurring_window_days": ("NM_FINANCE_RECURRING_WINDOW_DAYS", 120,
                              "recurring-charge / bill detection lookback"),
    "subscriptions_window_days": ("NM_FINANCE_SUBSCRIPTIONS_WINDOW_DAYS",
                                  365, "subscription audit lookback"),
    "guard_window_days": ("NM_FINANCE_GUARD_WINDOW_DAYS", 90,
                          "outgoing-transfer baseline lookback"),
    "known_recipients_window_days": (
        "NM_FINANCE_KNOWN_RECIPIENTS_WINDOW_DAYS", 180,
        "known-recipient lookback"),
}


def _raw(env: str) -> str | None:
    value = os.environ.get(env)
    if value is None:
        return None
    value = value.strip()
    return value or None


def env_max(env: str) -> float | None:
    """Positive cap from ``env``; None (= unlimited) when unset/0/bad."""
    raw = _raw(env)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def env_cap_or_default(env: str, default: float) -> float | None:
    """Validation ceiling: unset/bad -> ``default`` (legacy sanity
    bound, e.g. budget_pct is a fraction not a percent), explicit
    ``0`` -> None (unlimited), positive -> that ceiling."""
    raw = _raw(env)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else None


def env_window_days(env: str, default: int) -> int:
    """Window days from ``env``; unset/bad -> ``default``, 0 -> all history."""
    raw = _raw(env)
    if raw is None:
        return default
    try:
        value = int(float(raw))
    except ValueError:
        return default
    return value if value > 0 else 0


def apply_max(items: list[Any], env: str) -> list[Any]:
    """``items`` truncated to the ``env`` cap, or whole when unlimited."""
    cap = env_max(env)
    if cap is None:
        return items
    return items[: int(cap)]


def effective_limit(requested: int | None, env: str) -> int | None:
    """Resolve a caller limit against an env cap.

    ``requested`` None/<=0 means the caller asked for everything;
    the env cap (when set) still ceilings it.  Returns None for
    genuinely unlimited.
    """
    cap = env_max(env)
    cap_i = int(cap) if cap is not None else None
    if requested is None or requested <= 0:
        return cap_i
    if cap_i is None:
        return int(requested)
    return min(int(requested), cap_i)


def clamp_window(days: int, *, minimum: int = 1) -> int:
    """A user-supplied window: floored at ``minimum``, ceilinged only
    by NM_FINANCE_WINDOW_MAX_DAYS (unset = no ceiling)."""
    days = max(minimum, int(days))
    cap = env_max("NM_FINANCE_WINDOW_MAX_DAYS")
    if cap is not None:
        days = min(days, int(cap))
    return days


def truncate_detail(text: Any) -> str:
    """Error/detail text, truncated only if NM_FINANCE_DETAIL_MAX_CHARS set."""
    out = str(text)
    cap = env_max("NM_FINANCE_DETAIL_MAX_CHARS")
    if cap is not None:
        return out[: int(cap)]
    return out


def cap_status() -> dict[str, Any]:
    """Every knob, its env var, and its current effective value.

    ``effective: None`` reads as unlimited (caps) — never dressed up
    as a number.  Raw env values are reported so a typo'd knob is
    visible instead of silently unlimited.
    """
    caps: dict[str, Any] = {}
    for knob, (env, what) in CAP_KNOBS.items():
        if knob in _VALIDATION_DEFAULTS:
            effective = env_cap_or_default(
                env, _VALIDATION_DEFAULTS[knob])
            caps[knob] = {
                "env": env, "ceilings": what, "raw": _raw(env),
                "effective": effective,
                "unlimited": effective is None,
                "legacy_default": _VALIDATION_DEFAULTS[knob],
                "note": "validation ceiling: unset keeps the legacy "
                        "default, 0 = unlimited",
            }
            continue
        caps[knob] = {
            "env": env,
            "ceilings": what,
            "raw": _raw(env),
            "effective": env_max(env),
            "unlimited": env_max(env) is None,
        }
    windows: dict[str, Any] = {}
    for knob, (env, default, what) in WINDOW_KNOBS.items():
        effective = env_window_days(env, default)
        windows[knob] = {
            "env": env,
            "windows": what,
            "raw": _raw(env),
            "legacy_default_days": default,
            "effective_days": effective,
            "all_history": effective == 0,
        }
    return {"caps": caps, "windows": windows}


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The knobs above were already env-driven; registering the specs here
# makes them visible in the caps-status view (/core caps, nm core
# caps). CAP_KNOBS default to unlimited (0) except the two validation
# ceilings (protective, legacy defaults); WINDOW_KNOBS keep their
# legacy lookback defaults with 0 = all history. The two TTL knobs
# (NM_FINANCE_BALANCE_CACHE_TTL_SECONDS, NM_FINANCE_STAGED_TTL_SECONDS)
# are deliberately NOT registered: 0 does not mean unlimited for
# them — 0 disables balance caching, and for staged transfers 0
# keeps the 15-minute safety default — so the registry's
# 0 = unlimited contract would misdescribe them.
_FINANCE_CAP_SPECS: list[tuple[str, int | float, str, bool]] = [
    (env, 0, what, False) for _knob, (env, what) in CAP_KNOBS.items()
    if _knob not in _VALIDATION_DEFAULTS
] + [
    (env, _VALIDATION_DEFAULTS[_knob], what, True)
    for _knob, (env, what) in CAP_KNOBS.items()
    if _knob in _VALIDATION_DEFAULTS
] + [
    (env, default, what, False)
    for _knob, (env, default, what) in WINDOW_KNOBS.items()
]

for _key, _default, _what, _protective in _FINANCE_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="finance", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap


def fx_cache_ttl_s() -> float:
    """FX rate cache freshness, seconds (default 86400 = 24h).

    ``NM_FINANCE_FX_CACHE_TTL_S``; 0 = cache forever (a rate is only
    refetched when the provider supplies a next-update). Unset or
    unparsable keeps the 24h default.
    """
    raw = _raw("NM_FINANCE_FX_CACHE_TTL_S")
    if raw is None:
        return 86400.0
    try:
        value = float(raw)
    except ValueError:
        return 86400.0
    return value if value > 0 else 0.0


def guard_min_history() -> int:
    """Fewest samples before the guard baselines (default 3).

    ``NM_FINANCE_GUARD_MIN_HISTORY``; 0 = baseline on any sample
    (no minimum). Unset or unparsable keeps the default.
    """
    raw = _raw("NM_FINANCE_GUARD_MIN_HISTORY")
    if raw is None:
        return 3
    try:
        value = int(float(raw))
    except ValueError:
        return 3
    return value if value > 0 else 0


# ── central cap registry, slice 13 additions ─────────────────────────
_FINANCE_CAP_SPECS_13: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_FINANCE_FX_CACHE_TTL_S", 86400.0,
     "FX rate cache freshness, seconds", False),
    ("NM_FINANCE_GUARD_MIN_HISTORY", 3,
     "fewest samples before the guard baselines", False),
)

for _key, _default, _what, _protective in _FINANCE_CAP_SPECS_13:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="finance", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap
