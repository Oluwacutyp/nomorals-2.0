"""Env-configurable limits for marketing (census #14, no-caps rule).

Every hard cap that used to live as a literal in this package reads an
``NM_MARKETING_*`` env var at call time:

* unset / ``0`` / negative / unparsable -> the knob's documented
  default. For pure caps (send attempts, metric-history retention,
  SMS truncation) that default is **unlimited** (``0``).
* a positive value is the finite cap the owner chose.

A few limits are protective rather than caps on the owner — failure
ledger ring, per-provider send rate, profile batch envelope, retry
backoff base, warmup ramp length, guardrail cooldown. Those keep a
finite named default (documented per knob below) and are still fully
env-configurable; setting them to ``0`` disables the protection
(unlimited / no delay / no cooldown) where that is meaningful.

Knobs:
    NM_MARKETING_SEND_MAX_ATTEMPTS      0/unset = retry forever
                                        (exponential backoff still
                                        applies); N = dead after N.
    NM_MARKETING_SEND_BATCH             unset = profile envelope
                                        (termux 10 ... workstation
                                        1000); 0 = drain all due;
                                        N = at most N per process().
    NM_MARKETING_SEND_RATE_PER_MINUTE   default for a newly
                                        registered provider; unset =
                                        30/min protective; 0 =
                                        unlimited; N = N/min.
                                        (A rate stored on an existing
                                        provider row wins; 0 there
                                        also means unlimited.)
    NM_MARKETING_SEND_BACKOFF_BASE_S    retry backoff base seconds;
                                        unset = 60; 0 = retry at once.
    NM_MARKETING_WARMUP_DAYS            warmup ramp length; unset =
                                        21; any positive value used
                                        as-is (no 3..60 clamp).
    NM_MARKETING_SMS_MAX_CHARS          Twilio body truncation;
                                        0/unset = send whole body
                                        (Twilio segments it); N =
                                        truncate to N chars.
    NM_MARKETING_FAILURE_LEDGER         failure ring size; unset =
                                        200 protective; 0 = unlimited.
    NM_MARKETING_GUARDRAIL_COOLDOWN_S   default rule cooldown; unset
                                        = 86400 (24h protective);
                                        0 = no cooldown.
    NM_MARKETING_METRIC_HISTORY_DAYS    guardrail metric snapshot
                                        retention; 0/unset = keep
                                        forever; N = prune older.
    NM_MARKETING_AEO_BRAND              brand the weekly AEO tick
                                        tracks (unset = tick skips
                                        honestly, nothing fabricated).
    NM_MARKETING_AEO_PROMPTS            ';'-separated prompts for
                                        the weekly tick (unset =
                                        default prompt set).
    NM_MARKETING_AEO_SPEC / NM_MARKETING_GUARDRAILS_SPEC /
    NM_MARKETING_SEND_DRAIN_SPEC        scheduler specs for the
                                        three marketing jobs (durable
                                        scheduler syntax, e.g.
                                        'cron 0 9 * * MON',
                                        'every 15m'); unset = the
                                        built-in defaults in jobs.py.
"""

from __future__ import annotations

import os

__all__ = ["env_int", "env_float", "env_str", "knob_status", "KNOBS"]

#: (env name, default-when-unset description) — for status surfaces.
KNOBS: tuple[tuple[str, str], ...] = (
    ("NM_MARKETING_SEND_MAX_ATTEMPTS", "unlimited"),
    ("NM_MARKETING_SEND_BATCH", "profile envelope"),
    ("NM_MARKETING_SEND_RATE_PER_MINUTE", "30/min protective"),
    ("NM_MARKETING_SEND_BACKOFF_BASE_S", "60s"),
    ("NM_MARKETING_WARMUP_DAYS", "21"),
    ("NM_MARKETING_SMS_MAX_CHARS", "unlimited"),
    ("NM_MARKETING_FAILURE_LEDGER", "200 protective"),
    ("NM_MARKETING_GUARDRAIL_COOLDOWN_S", "86400 protective"),
    ("NM_MARKETING_METRIC_HISTORY_DAYS", "unlimited"),
    ("NM_MARKETING_AEO_BRAND", "unset (weekly tick skips)"),
    ("NM_MARKETING_AEO_PROMPTS", "default prompt set"),
    ("NM_MARKETING_AEO_SPEC", "cron 0 9 * * MON"),
    ("NM_MARKETING_GUARDRAILS_SPEC", "cron 0 6 * * *"),
    ("NM_MARKETING_SEND_DRAIN_SPEC", "every 15m"),
    ("NM_MARKETING_WORKERS", "runtime tune lane width"),
    ("NM_MARKETING_OWNER_RESERVE", "runtime tune owner reserve"),
    ("NM_MARKETING_AEO_WORKERS", "8 (1 = serial)"),
    ("NM_MARKETING_SEND_WORKERS", "8 (1 = serial)"),
    ("NM_MARKETING_SEND_CLAIM_TTL_S", "300"),
    ("NM_MARKETING_GUARDRAIL_WORKERS", "8 (1 = serial)"),
    ("NM_MARKETING_LEARNING", "on"),
)


def env_str(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


def env_int(name: str, default: int = 0) -> int:
    """Int knob: unset/unparsable -> ``default``; explicit value wins
    (including 0, which callers treat as unlimited/disabled)."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float = 0.0) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def knob_status() -> dict[str, dict[str, str]]:
    """{knob: {value: set-value-or-'', default: description}}.

    Values are shown only for non-secret knobs — every knob here is a
    limit/spec/brand, never a credential.
    """
    return {
        name: {"value": (os.environ.get(name) or "").strip(),
               "default": default}
        for name, default in KNOBS
    }


# ── central cap registry (hard-cap sweep, slice 13) ──────────────────
# The numeric knobs above were already env-driven; registering the
# specs here makes them visible in the caps-status view (/core caps,
# nm core caps). Deliberately not registered: NM_MARKETING_AEO_BRAND
# and NM_MARKETING_AEO_PROMPTS (content, not caps), the three *_SPEC
# scheduler specs (cron strings, not numeric caps), and
# NM_MARKETING_SEND_BATCH (its default is a profile-dependent
# envelope — termux 10 … workstation 1000 — not a single number, so
# the registry's numeric default cannot describe it).
_MARKETING_CAP_SPECS: tuple[tuple[str, int | float, str, bool], ...] = (
    ("NM_MARKETING_SEND_MAX_ATTEMPTS", 0,
     "send attempts before a message is dead (0 = retry forever)",
     False),
    ("NM_MARKETING_SEND_RATE_PER_MINUTE", 30,
     "per-provider send rate for a newly registered provider, /min",
     True),
    ("NM_MARKETING_SEND_BACKOFF_BASE_S", 60,
     "retry backoff base, seconds", False),
    ("NM_MARKETING_WARMUP_DAYS", 21,
     "warmup ramp length, days", False),
    ("NM_MARKETING_SMS_MAX_CHARS", 0,
     "Twilio body truncation, chars", False),
    ("NM_MARKETING_FAILURE_LEDGER", 200,
     "failure-ledger ring size", True),
    ("NM_MARKETING_GUARDRAIL_COOLDOWN_S", 86400,
     "default guardrail rule cooldown, seconds", True),
    ("NM_MARKETING_METRIC_HISTORY_DAYS", 0,
     "guardrail metric snapshot retention, days", False),
)

for _key, _default, _what, _protective in _MARKETING_CAP_SPECS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_key, _default, area="marketing", what=_what,
                  protective=_protective)
del _key, _default, _what, _protective, _register_cap
