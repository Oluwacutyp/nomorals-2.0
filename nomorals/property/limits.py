"""Env-configurable limits for the property package (census #14).

No hard caps: every limit that used to be a literal in the package
(field truncations, comps shown, history windows, the failure-ledger
ring) is read from an ``NM_PROPERTY_*`` env var. Unset means the
documented default — unlimited for everything that touches user work
or user data. Setting a knob to ``0`` / ``unlimited`` / ``none``
also means unlimited; a positive integer caps at that value; garbage
falls back to the default rather than crashing a tenant flow.

Two defaults are deliberately NOT unlimited, and are flagged in
``standalone.status()``:

- ``NM_PROPERTY_FAILURE_LEDGER_MAX`` defaults to 200 — the diagnostic
  ring's size is asserted by the pre-existing failure-ledger tests
  (total failure count is never capped). ``0`` makes it unlimited.
  Read at import time (the ring is a ``deque(maxlen=...)``), so
  changing it needs a restart.
- ``NM_PROPERTY_ADDRESS_WINDOW_CHARS`` defaults to 80 — it is the
  address-extraction window in scamcheck, not a cap on work; an
  unbounded window would swallow the rest of a one-line listing into
  the normalized address and break duplicate matching. ``0`` makes
  it line-bounded-unlimited.
"""

from __future__ import annotations

import os

__all__ = ["cap", "clip", "take", "KNOBS", "knob_values"]

_UNLIMITED_WORDS = {"", "0", "-1", "unlimited", "none", "inf", "infinity"}


def cap(name: str, default: int | None = None) -> int | None:
    """Effective cap for env knob *name*: int, or None = unlimited.

    Unset → *default*. ``0``/``unlimited``/``none`` → None.
    Positive int → that int. Anything else → *default*.
    """
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _UNLIMITED_WORDS:
        return None
    try:
        number = int(value)
    except ValueError:
        return default
    return number if number > 0 else None


def clip(text: str) -> str:
    """Clip a stored/displayed field per NM_PROPERTY_MAX_FIELD_CHARS.

    Default unlimited: user data (addresses, names, labels, evidence)
    is never silently truncated unless the owner sets a cap.
    """
    limit = cap("NM_PROPERTY_MAX_FIELD_CHARS")
    if limit is None:
        return text
    return text[:limit]


def take(seq, name: str, default: int | None = None) -> list:
    """First-N of *seq* per env knob *name* (None cap = all of it)."""
    limit = cap(name, default)
    items = list(seq)
    return items if limit is None else items[:limit]


#: knob → (default, what it bounds). Default None = unlimited.
KNOBS: dict[str, tuple[int | None, str]] = {
    "NM_PROPERTY_MAX_FIELD_CHARS": (
        None, "stored/displayed field length (addresses, names, "
              "labels, evidence)"),
    "NM_PROPERTY_MAX_COMPS_SHOWN": (
        None, "comparables shown in a value estimate (was 8)"),
    "NM_PROPERTY_HISTORY_LIMIT": (
        None, "value-estimate history/trend window (was 20)"),
    "NM_PROPERTY_MAX_HISTORY_IMPORT": (
        None, "rental-history entries imported on passport "
              "generate (was 10)"),
    "NM_PROPERTY_MAX_SIGNAL_REASONS": (
        None, "general scam-signal reasons shown (was 4)"),
    "NM_PROPERTY_FAILURE_LEDGER_MAX": (
        200, "failure-ledger ring size; total count uncapped; "
             "0 = unlimited; read at import"),
    "NM_PROPERTY_ADDRESS_WINDOW_CHARS": (
        80, "scamcheck address-extraction window; "
            "0 = line-bounded unlimited"),
}


def knob_values() -> dict[str, dict]:
    """Effective value of every knob, for status reporting."""
    out: dict[str, dict] = {}
    for name, (default, purpose) in KNOBS.items():
        effective = cap(name, default)
        out[name] = {
            "effective": effective,
            "unlimited": effective is None,
            "default": default,
            "env_set": name in os.environ,
            "purpose": purpose,
        }
    return out
