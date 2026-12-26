"""Preferences configuration — every knob env-configurable, no caps.

All limits default to unlimited (``0`` / empty) per the house rule:
a limit that exists must be user-configurable with unlimited as the
default.  Weights keep their historic defaults (approve ``+1.0``,
disapprove ``-1.5`` — disapproval hits harder) but are tunable.

Env keys (all ``NM_PREFS_*``):

* ``NM_PREFS_STORE`` — explicit store path (sqlite or ``.json``);
  default ``$NM_HOME/data/preferences.sqlite`` with ``NM_HOME``
  falling back to ``~/.nomorals`` (the settings home default, so the
  reader and the chat ``/prefs`` surface share one store).
* ``NM_PREFS_APPROVE_WEIGHT`` / ``NM_PREFS_DISAPPROVE_WEIGHT`` —
  signal deltas (disapprove is a magnitude; applied negative).
* ``NM_PREFS_READER_MODE`` — ``boost`` (default) | ``filter`` | ``off``.
  ``boost`` nudges consumer ranking by learned taste; ``filter``
  additionally drops candidates whose learned score is at/below
  ``NM_PREFS_FILTER_THRESHOLD`` (never empties a list); ``off``
  disables every reader hook.
* ``NM_PREFS_READER_WEIGHT`` — consumer-score units per learned
  weight point (default ``0.15``, sized for 0..1 consumer scores).
* ``NM_PREFS_READER_MAX_ADJ`` — optional clamp on one adjustment;
  ``0`` (default) = unlimited.
* ``NM_PREFS_FILTER_THRESHOLD`` — learned-score floor for filter
  mode (default ``-1.5``, i.e. one disapproval).
* ``NM_PREFS_SIGNALS_LIMIT`` / ``NM_PREFS_RANK_LIMIT`` — display
  limits; ``0`` (default) = unlimited.

Only the standard library is imported; values are read live on each
call so env changes apply without a restart.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

__all__ = [
    "approve_weight", "disapprove_weight", "reader_mode",
    "reader_weight", "reader_max_adj", "filter_threshold",
    "signals_limit", "rank_limit", "store_path", "READER_MODES",
]

READER_MODES = ("boost", "filter", "off")


def _float(name: str, default: float) -> float:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    # "nan"/"inf" parse as floats but would poison every weight
    # they touch — a non-finite knob is garbage, named by falling
    # back to the documented default, never applied.
    return value if math.isfinite(value) else default


def _int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def approve_weight() -> float:
    return _float("NM_PREFS_APPROVE_WEIGHT", 1.0)


def disapprove_weight() -> float:
    """Magnitude of a disapproval delta (applied negative)."""
    return abs(_float("NM_PREFS_DISAPPROVE_WEIGHT", 1.5))


def reader_mode() -> str:
    raw = (os.environ.get("NM_PREFS_READER_MODE") or "").strip().lower()
    return raw if raw in READER_MODES else "boost"


def reader_weight() -> float:
    return _float("NM_PREFS_READER_WEIGHT", 0.15)


def reader_max_adj() -> float:
    """Clamp for one adjustment; 0 = unlimited (the default)."""
    return abs(_float("NM_PREFS_READER_MAX_ADJ", 0.0))


def filter_threshold() -> float:
    return _float("NM_PREFS_FILTER_THRESHOLD", -1.5)


def signals_limit() -> int:
    """0 = unlimited (the default)."""
    return max(0, _int("NM_PREFS_SIGNALS_LIMIT", 0))


def rank_limit() -> int:
    """0 = unlimited (the default)."""
    return max(0, _int("NM_PREFS_RANK_LIMIT", 0))


def store_path() -> Path:
    """The durable preference store shared by chat, CLI, brain, readers."""
    explicit = (os.environ.get("NM_PREFS_STORE") or "").strip()
    if explicit:
        return Path(os.path.expanduser(explicit))
    # Blank NM_HOME falls through to the legacy NOMORALS_HOME and
    # then ~/.nomorals — never the current directory.
    home = ((os.environ.get("NM_HOME") or "").strip()
            or (os.environ.get("NOMORALS_HOME") or "").strip()
            or "~/.nomorals")
    return Path(os.path.expanduser(home)) / "data" / "preferences.sqlite"
