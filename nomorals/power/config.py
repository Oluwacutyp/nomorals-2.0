"""Power scheduler configuration — env-overridable, unlimited by default.

Every knob the :class:`nomorals.power.scheduler.PowerAwareScheduler`
takes is readable here so the brain tool, the CLI and the scheduler
tick all agree on one configuration. ``0`` means unlimited wherever a
cap is involved (backoff caps, max deferrals).

Env vars (all optional; unset = the documented default):

* ``NM_POWER_DEFERRAL_BACKOFF_S`` — base deferral delay (default 30s)
* ``NM_POWER_BUDGET_BACKOFF_S`` — base budget delay (default 60s)
* ``NM_POWER_DEFERRAL_BACKOFF_CAP`` — deferral backoff cap (default
  1800s; ``0`` = no cap)
* ``NM_POWER_BUDGET_BACKOFF_CAP`` — budget backoff cap (default 3600s;
  ``0`` = no cap)
* ``NM_POWER_BACKOFF_STRATEGY`` — ``full`` | ``equal`` | ``decorrelated``
  | ``none`` (default ``full``)
* ``NM_POWER_MAX_DEFERRALS`` — deferrals before a task escalates
  (default 10; ``0`` = never escalate on count — deadline still applies)
* ``NM_POWER_LOW_BATTERY_PCT`` — low-battery threshold (default 30;
  see :mod:`nomorals.power.monitor`)
* ``NM_POWER_TICK_SPEC`` — scheduler spec for the power tick job
  (default ``every 5m``)
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "power_config",
    "scheduler_kwargs",
    "tick_spec",
]

_DEFAULTS: dict[str, Any] = {
    "deferral_backoff_s": 30.0,
    "budget_backoff_s": 60.0,
    "deferral_backoff_cap": 1800.0,
    "budget_backoff_cap": 3600.0,
    "backoff_strategy": "full",
    "max_deferrals": 10,
    "low_battery_pct": 30.0,
    "tick_spec": "every 5m",
}

_ENV: dict[str, str] = {
    "deferral_backoff_s": "NM_POWER_DEFERRAL_BACKOFF_S",
    "budget_backoff_s": "NM_POWER_BUDGET_BACKOFF_S",
    "deferral_backoff_cap": "NM_POWER_DEFERRAL_BACKOFF_CAP",
    "budget_backoff_cap": "NM_POWER_BUDGET_BACKOFF_CAP",
    "backoff_strategy": "NM_POWER_BACKOFF_STRATEGY",
    "max_deferrals": "NM_POWER_MAX_DEFERRALS",
    "low_battery_pct": "NM_POWER_LOW_BATTERY_PCT",
    "tick_spec": "NM_POWER_TICK_SPEC",
}


def _coerce(key: str, raw: str) -> Any:
    default = _DEFAULTS[key]
    if isinstance(default, float):
        try:
            return float(raw)
        except ValueError:
            return default
    if isinstance(default, int):
        try:
            return int(raw)
        except ValueError:
            return default
    return raw.strip() or default


def power_config() -> dict[str, Any]:
    """Effective power configuration after env overrides."""
    cfg: dict[str, Any] = dict(_DEFAULTS)
    for key, env_name in _ENV.items():
        raw = os.environ.get(env_name)
        if raw is None or not str(raw).strip():
            continue
        cfg[key] = _coerce(key, str(raw))
    # A 0 cap means "no cap" downstream; keep the 0 visible.
    return cfg


def scheduler_kwargs(*, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Keyword args for ``PowerAwareScheduler(...)`` from env + overrides.

    ``max_deferrals`` is a per-task default, not a constructor arg, so
    it is returned under that key for the caller to pass to
    ``dispatch()``; the rest map 1:1 onto the constructor.
    """
    cfg = power_config()
    if overrides:
        for key, value in overrides.items():
            if key in cfg and value is not None:
                cfg[key] = value
    return {
        "deferral_backoff_s": float(cfg["deferral_backoff_s"]),
        "budget_backoff_s": float(cfg["budget_backoff_s"]),
        "deferral_backoff_cap": float(cfg["deferral_backoff_cap"]),
        "budget_backoff_cap": float(cfg["budget_backoff_cap"]),
        "backoff_strategy": str(cfg["backoff_strategy"]),
        "max_deferrals": int(cfg["max_deferrals"]),
    }


def tick_spec() -> str:
    """Scheduler spec for the power tick job."""
    return str(power_config()["tick_spec"])
