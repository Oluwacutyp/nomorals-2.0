"""Registered caps for the preferences package — no hard caps.

The ``NM_PREFS_*`` knobs were already env-driven at their call
sites in :mod:`nomorals.preferences.config`; this table only
registers the ones whose 0 means unlimited, so they show up in the
caps-status view (``/core caps``, ``nm core caps``). Registration
only — call sites keep their own resolution, so behaviour is
unchanged. The table lives here (rather than in ``config.py``)
because that module is stdlib-only by design.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 33):

* ``NM_PREFS_RANK_LIMIT`` / ``NM_PREFS_SIGNALS_LIMIT``
  (``config.py:rank_limit`` / ``signals_limit``): display limits;
  0 (the default) = unlimited.
* ``NM_PREFS_READER_MAX_ADJ`` (``config.py:reader_max_adj``):
  optional clamp on one preference-reader adjustment; 0 (the
  default) = unlimited. The memory analogue
  (``NM_MEMORY_WEIGHT_MAX_STEP``) is registered the same way.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE33.md):

* ``NM_PREFS_FILTER_THRESHOLD`` — a learned-score floor for filter
  mode (default -1.5); a threshold, and 0 changes the verdict
  rather than lifting a bound.
* ``NM_PREFS_READER_WEIGHT`` — a tuning weight (default 0.15),
  not a bound.
* ``NM_PREFS_READER_MODE`` / ``NM_PREFS_STORE`` — a mode string
  and a path, not bounds.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
PREFS_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    (
        "NM_PREFS_RANK_LIMIT",
        0,
        "most preference candidates ranked (0 = unlimited)",
        False,
    ),
    (
        "NM_PREFS_SIGNALS_LIMIT",
        0,
        "most preference signals listed (0 = unlimited)",
        False,
    ),
    (
        "NM_PREFS_READER_MAX_ADJ",
        0.0,
        "most one preference-reader adjustment may move (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in PREFS_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="preferences", what=_what,
                  protective=_protective)
del _env, _default, _what, _protective, _register_cap
