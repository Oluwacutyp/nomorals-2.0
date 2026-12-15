"""Registered caps for the memory package — no hard caps.

The ``NM_MEMORY_*`` knobs were already env-driven at their call
sites (``nomorals/memory/manager.py``, ``total_recall.py``); this
table only registers the ones whose 0 means unlimited, so they show
up in the caps-status view (``/core caps``, ``nm core caps``).
Registration only — call sites keep their own resolution, so
behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* WEIGHT_MAX_STEP (``manager.py:2206``): ``max_step > 0`` guards
  the clamp — 0 = unlimited step.
* TOMBSTONE_RETENTION_DAYS (``manager.py:1283`` "0 = forever,
  default", ``:1297``): 0 keeps tombstoned memories forever.
* TOTAL_RECALL_RETENTION_DAYS (``total_recall.py:474``):
  ``days <= 0`` returns without purging — 0 = keep forever.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_MEMORY_WEIGHT_FLOOR`` / ``NM_MEMORY_WEIGHT_CEILING`` —
  tuning bounds on a weight in [0, 1] (thresholds); 0 changes the
  verdict, never lifts a count bound.
* ``NM_MEMORY_TOTAL_RECALL_CONTEXT_LIMIT`` — 0 falls back to the
  default 5 (``brain.py:1681``), not unlimited.
* ``NM_MEMORY_MAINTENANCE_INTERVAL`` — a cadence (<= 0 disables).
* Every ``NM_MEMORY_*_MODE`` / ``NM_MEMORY_TWO_TIER`` /
  ``NM_MEMORY_TOTAL_RECALL_ENABLED`` — mode strings / booleans.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
MEMORY_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    (
        "NM_MEMORY_WEIGHT_MAX_STEP",
        0.10,
        "most a recall weight may move per tune (0 = unlimited step)",
        False,
    ),
    (
        "NM_MEMORY_TOMBSTONE_RETENTION_DAYS",
        0,
        "days tombstoned memories are kept (0 = forever)",
        False,
    ),
    (
        "NM_MEMORY_TOTAL_RECALL_RETENTION_DAYS",
        0,
        "days total-recall messages are kept (0 = forever)",
        False,
    ),
)

for _env, _default, _what, _protective in MEMORY_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="memory", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
