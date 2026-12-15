"""Configurable limits for the legal subsystem — no hard caps.

Every former hard-coded cap in ``nomorals.legal`` reads through here.
Convention (system-wide): ``0`` means unlimited and is the default,
except protective caps whose finite default is named below and can
still be raised or set to ``0`` (unlimited) by the owner. Values are
read from the environment on every call, so a change takes effect
without a restart. Invalid values fall back to the default — a typo
must never silently cap (or uncap) the subsystem.

Env keys (registered ``direct:`` in ``nomorals/core/config.py``):

* ``NM_LEGAL_MAX_RESEARCH_VARIANTS`` — query variants per research
  call. Default ``0`` (unlimited; the synonym families bound it
  naturally). Was hard-coded ``7``.
* ``NM_LEGAL_MAX_FAILURES`` — failure-ledger ring size. Default ``0``
  (unlimited — slice 7: a failure ledger must not silently drop);
  set a positive N to keep newest N.
* ``NM_LEGAL_MAX_DOC_CHARS`` — contract text stored per portfolio
  entry. Default ``0`` (unlimited). Was hard-truncated at 200,000.
* ``NM_LEGAL_PORTFOLIO_ALERT_DAYS`` — due-alert lookahead window for
  the daily portfolio tick. Named default ``14`` days; ``0`` = every
  open obligation, however far out.
* ``NM_LEGAL_PORTFOLIO_JOB`` / ``NM_LEGAL_REGWATCH_JOB`` — ``off``
  disables that daily job's registration (and removes a stale one);
  anything else (default) registers it.
* ``NM_LEGAL_PORTFOLIO_SPEC`` / ``NM_LEGAL_REGWATCH_SPEC`` — durable
  scheduler spec override (e.g. ``cron 0 8 * * *``, ``daily 08:00``).
"""

from __future__ import annotations

import os
from typing import Any

__all__ = [
    "PROTECTIVE_MAX_FAILURES",
    "DEFAULT_PORTFOLIO_ALERT_DAYS",
    "max_research_variants",
    "max_failures",
    "max_doc_chars",
    "portfolio_alert_days",
    "portfolio_job_enabled",
    "regwatch_job_enabled",
    "portfolio_spec",
    "regwatch_spec",
    "caps",
    "format_caps",
]

#: Default for the failure-ledger ring (named, and overridable —
#: including to a positive cap — via NM_LEGAL_MAX_FAILURES).
#: 0 = unlimited (slice 7: no silent drop by default).
PROTECTIVE_MAX_FAILURES = 0

#: Named default lookahead (days) for portfolio due alerts.
DEFAULT_PORTFOLIO_ALERT_DAYS = 14.0

_DEFAULT_PORTFOLIO_SPEC = "cron 0 8 * * *"   # 08:00 daily
_DEFAULT_REGWATCH_SPEC = "cron 0 7 * * *"    # 07:00 daily, pre-briefing


def _env_int(key: str, default: int) -> int:
    raw = os.environ.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def _env_float(key: str, default: float) -> float:
    raw = os.environ.get(key)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return value if value >= 0 else default


def _env_on(key: str) -> bool:
    raw = os.environ.get(key)
    if raw is None:
        return True
    return str(raw).strip().lower() not in ("0", "off", "no", "false", "")


def max_research_variants() -> int:
    """Query variants per research call; 0 = unlimited (default)."""
    return _env_int("NM_LEGAL_MAX_RESEARCH_VARIANTS", 0)


def max_failures() -> int:
    """Failure-ledger ring size; protective default, 0 = unlimited."""
    return _env_int("NM_LEGAL_MAX_FAILURES", PROTECTIVE_MAX_FAILURES)


def max_doc_chars() -> int:
    """Stored contract-text chars per entry; 0 = unlimited (default)."""
    return _env_int("NM_LEGAL_MAX_DOC_CHARS", 0)


def clip_doc(text: str) -> str:
    """Apply :func:`max_doc_chars` to stored contract text."""
    cap = max_doc_chars()
    text = text or ""
    return text[:cap] if cap else text


def portfolio_alert_days() -> float:
    """Due-alert lookahead in days; 0 = all open obligations."""
    return _env_float("NM_LEGAL_PORTFOLIO_ALERT_DAYS",
                      DEFAULT_PORTFOLIO_ALERT_DAYS)


def portfolio_job_enabled() -> bool:
    return _env_on("NM_LEGAL_PORTFOLIO_JOB")


def regwatch_job_enabled() -> bool:
    return _env_on("NM_LEGAL_REGWATCH_JOB")


def portfolio_spec() -> str:
    return (os.environ.get("NM_LEGAL_PORTFOLIO_SPEC") or "").strip() \
        or _DEFAULT_PORTFOLIO_SPEC


def regwatch_spec() -> str:
    return (os.environ.get("NM_LEGAL_REGWATCH_SPEC") or "").strip() \
        or _DEFAULT_REGWATCH_SPEC


def caps() -> dict[str, Any]:
    """Every legal limit, resolved live — the honest caps surface."""
    return {
        "NM_LEGAL_MAX_RESEARCH_VARIANTS": max_research_variants(),
        "NM_LEGAL_MAX_FAILURES": max_failures(),
        "NM_LEGAL_MAX_DOC_CHARS": max_doc_chars(),
        "NM_LEGAL_PORTFOLIO_ALERT_DAYS": portfolio_alert_days(),
        "NM_LEGAL_PORTFOLIO_JOB": portfolio_job_enabled(),
        "NM_LEGAL_REGWATCH_JOB": regwatch_job_enabled(),
        "NM_LEGAL_PORTFOLIO_SPEC": portfolio_spec(),
        "NM_LEGAL_REGWATCH_SPEC": regwatch_spec(),
    }


def _shown(value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if value == 0:
        return "0 (unlimited)"
    return str(value)


def format_caps() -> str:
    """Designed caps block; each env key on its own line."""
    lines = [
        "⚖️ Legal limits — every cap is yours to set (0 = unlimited)",
        "─" * 44,
    ]
    for key, value in caps().items():
        lines.append(f"  {key} = {_shown(value)}")
    lines += [
        "─" * 44,
        "Default: NM_LEGAL_MAX_FAILURES=0 (unlimited; set a positive N "
        "to keep newest N).",
        "Set any of these in the environment; they apply live, "
        "no restart needed.",
    ]
    return "\n".join(lines)


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The numeric knobs above were already env-driven; registering the
# specs here makes them visible in the caps-status view (/core caps,
# nm core caps). The JOB toggles and SPEC cron strings are not
# numeric caps and are not registered.
_LEGAL_CAP_SPECS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_LEGAL_MAX_RESEARCH_VARIANTS", 0,
     "query variants per research call", False),
    ("NM_LEGAL_MAX_FAILURES", PROTECTIVE_MAX_FAILURES,
     "failure-ledger ring size", False),
    ("NM_LEGAL_MAX_DOC_CHARS", 0,
     "contract text stored per portfolio entry, chars", False),
    ("NM_LEGAL_PORTFOLIO_ALERT_DAYS", DEFAULT_PORTFOLIO_ALERT_DAYS,
     "portfolio due-alert lookahead, days", False),
)

for _key, _default, _what, _protective in _LEGAL_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="legal", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap
