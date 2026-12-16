"""Registered caps for the planning package — no hard caps.

The ``NM_PLANNING_*`` knobs were already env-driven at their call
sites in :mod:`nomorals.planning.config`; this table only registers
the ones whose 0 means unlimited, so they show up in the
caps-status view (``/core caps``, ``nm core caps``). Registration
only — call sites keep their own resolution, so behaviour is
unchanged. The table lives here (rather than in ``config.py``)
because that module is stdlib-only by design.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 33):

* ``NM_PLANNING_MAX_LIST`` (``config.py:max_list`` / ``cap_list``):
  list rendering cap; 0 (the default) = unlimited, and truncation
  — when a cap is set — is always reported, never silent.
* ``NM_PLANNING_MAX_MC_ITERATIONS`` (``config.py:mc_max_iterations``):
  Monte-Carlo iteration clamp; 0 (the default) = no clamp. The
  per-call default stays ``_DEFAULT_MC_ITERATIONS`` = 10,000 when
  the caller passes nothing.
* ``NM_PLANNING_MAX_MC_STEPS`` (``config.py:mc_max_steps``): most
  steps per Monte-Carlo run; 0 (the default) = unlimited. It was
  a hard 200-step refusal before the cap became configurable.
* ``NM_PLANNING_MAX_FAILURES`` (``config.py:max_failures``): the
  live failure-ledger ring size for ``planning/failures.py``; 0
  (the default) = unlimited. The module constant ``_MAX_FAILURES``
  = 0 is only the pre-config fallback for the module-level deque.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE33.md):

* ``NM_PLANNING_MAX_WIDEN`` — no such knob; the widening clamp
  (``estimates.py:_MAX_WIDEN`` = 4.0) is a clamp on a derived
  multiplier, and 0 would mean "never widen", not unlimited.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
PLANNING_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_PLANNING_MAX_LIST",
        0,
        "most planning rows listed (0 = all)",
        False,
    ),
    (
        "NM_PLANNING_MAX_MC_ITERATIONS",
        0,
        "most Monte-Carlo iterations per estimate (0 = no clamp)",
        False,
    ),
    (
        "NM_PLANNING_MAX_MC_STEPS",
        0,
        "most steps per Monte-Carlo run (0 = unlimited)",
        False,
    ),
    (
        "NM_PLANNING_MAX_FAILURES",
        0,
        "most planning failure-ledger entries kept (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in PLANNING_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="planning", what=_what,
                  protective=_protective)
del _env, _default, _what, _protective, _register_cap
