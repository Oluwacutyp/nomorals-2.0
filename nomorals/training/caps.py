"""L3 — training caps: every hard-coded training bound, env-configurable.

Census #18 (datasci + ta + training) found the training bounds hard-coded
in four places: ``MAX_STEPS=6000`` / ``MAX_ROW_CHARS=1600`` (the Colab
script + notebook ``finetune.py`` generates), ``_MAX_ROWS_HARD=50_000``
(``free_datasets.py``), ``BUFFER_CAPACITY=2000`` / ``MAX_RUNS=50``
(``continual_driver.py``), ``MAX_PENDING=500`` / ``MAX_RUNS=50``
(``distill_driver.py``).  Standing rule: no hard caps — every bound is
``NM_TRAIN_*``-configurable with the old value as the default and
``0 = unlimited``.

Semantics per cap (``0`` always means unlimited / unbounded):

* ``NM_TRAIN_MAX_STEPS`` (default 6000) — per-session step bound in the
  generated Colab script/notebook. ``0`` writes ``None`` there, i.e.
  the whole epoch in one session (the script already treats
  ``None`` as ``max_steps=-1``).
* ``NM_TRAIN_MAX_ROW_CHARS`` (default 1600) — per-row character trim
  budget in the generated notebook data cell. ``0`` writes ``None``,
  i.e. no character trim (the token-length filter still drops
  over-long rows).
* ``NM_TRAIN_MAX_ROWS`` (default 50000) — the fetch hard cap in
  ``free_datasets.fetch_dataset``. ``0`` removes the cap.
* ``NM_TRAIN_BUFFER_CAPACITY`` (default 2000) — continual replay
  buffer size. ``0`` keeps every pair (the store is a small JSON file;
  unbounded growth is the owner's explicit choice).
* ``NM_TRAIN_MAX_RUNS`` (default 50) — run-history rows kept by the
  continual / distill drivers. ``0`` keeps all history.
* ``NM_TRAIN_MAX_PENDING`` (default 500) — pending distill turns kept
  in the distill state. ``0`` keeps all pending turns.

A bound that protects against a runaway *cost* keeps a protective
default (the values above) — the default is the old hard-coded value,
so nothing changes unless the owner opts in — but every one of them
is overridable to ``0 = unlimited``.  An unparseable value falls back
to the default and logs a warning; it never crashes a run.
"""
from __future__ import annotations

import os
from typing import Any

from ..core.logging_setup import get_logger

_log = get_logger(__name__)

__all__ = [
    "buffer_capacity",
    "caps_snapshot",
    "max_pending",
    "max_row_chars",
    "max_rows_hard",
    "max_runs",
    "max_steps",
]

#: env var -> default. The single source of truth for every training cap.
CAPS: dict[str, int] = {
    "NM_TRAIN_MAX_STEPS": 6000,
    "NM_TRAIN_MAX_ROW_CHARS": 1600,
    "NM_TRAIN_MAX_ROWS": 50_000,
    "NM_TRAIN_BUFFER_CAPACITY": 2000,
    "NM_TRAIN_MAX_RUNS": 50,
    "NM_TRAIN_MAX_PENDING": 500,
}

#: env var -> registry description (caps sweep, slice 22).
_WHAT: dict[str, str] = {
    "NM_TRAIN_MAX_STEPS": "most steps per training session (0 = whole epoch)",
    "NM_TRAIN_MAX_ROW_CHARS": "most chars kept per training row (0 = no trim)",
    "NM_TRAIN_MAX_ROWS": "most rows fetched per dataset (0 = unlimited)",
    "NM_TRAIN_BUFFER_CAPACITY": "most pairs kept in the replay buffer (0 = keep all)",
    "NM_TRAIN_MAX_RUNS": "most run-history rows kept (0 = keep all)",
    "NM_TRAIN_MAX_PENDING": "most pending distill turns kept (0 = keep all)",
}

# ── cap registry (caps sweep, slice 22) ─────────────────────────────
# Registration only: the CAPS table above already drove every knob;
# this loop only makes them show up in the caps-status view
# (``/core caps``, ``nm core caps``). All six keep their protective
# finite defaults (the module docstring: a bound that protects
# against a runaway cost keeps a protective default) but every one
# is overridable to 0 = unlimited. Call sites keep their own
# ``env_int`` resolution, so behaviour is unchanged.
for _env, _default in CAPS.items():
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="train", what=_WHAT[_env], protective=True)
del _env, _default, _register_cap


def env_int(name: str, default: int) -> int:
    """Read an int env var; unparseable / negative falls back to default."""
    raw = os.environ.get(name, "")
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        _log.warning("training cap %s=%r is not an int — using default %d",
                     name, raw, default)
        return default
    if value < 0:
        _log.warning("training cap %s=%r is negative — using default %d",
                     name, raw, default)
        return default
    return value


def max_steps() -> int:
    """Per-session step bound (0 = unlimited, whole epoch)."""
    return env_int("NM_TRAIN_MAX_STEPS", CAPS["NM_TRAIN_MAX_STEPS"])


def max_row_chars() -> int:
    """Per-row character trim budget (0 = unlimited, no trim)."""
    return env_int("NM_TRAIN_MAX_ROW_CHARS", CAPS["NM_TRAIN_MAX_ROW_CHARS"])


def max_rows_hard() -> int:
    """Fetch hard cap in rows (0 = unlimited)."""
    return env_int("NM_TRAIN_MAX_ROWS", CAPS["NM_TRAIN_MAX_ROWS"])


def buffer_capacity() -> int:
    """Continual replay buffer size (0 = unbounded)."""
    return env_int("NM_TRAIN_BUFFER_CAPACITY", CAPS["NM_TRAIN_BUFFER_CAPACITY"])


def max_runs() -> int:
    """Run-history rows kept by the continual / distill drivers (0 = all)."""
    return env_int("NM_TRAIN_MAX_RUNS", CAPS["NM_TRAIN_MAX_RUNS"])


def max_pending() -> int:
    """Pending distill turns kept in the distill state (0 = all)."""
    return env_int("NM_TRAIN_MAX_PENDING", CAPS["NM_TRAIN_MAX_PENDING"])


def caps_snapshot() -> dict[str, Any]:
    """Every cap with its effective value, default, env var and meaning.

    The ``nm train --plan`` / ``train_plan`` output carries this, so a
    run's bounds are visible before it starts — and so ``0 = unlimited``
    is a deliberate, visible choice, not a silent one.
    """
    out: dict[str, Any] = {}
    for name, default in CAPS.items():
        value = env_int(name, default)
        out[name] = {
            "value": value,
            "default": default,
            "unlimited": value == 0,
            "from_env": name in os.environ,
        }
    return out
