"""Registered caps for the arena — no hard caps.

The ``NM_ARENA_*`` knobs were already env-driven at their call
sites; this table only registers the ones whose 0 means unlimited,
so they show up in the caps-status view (``/core caps``,
``nm core caps``). Registration only — call sites keep their own
resolution, so behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* ANTI_REPEAT_WINDOW (``topics.py:517`` "0 disables",
  ``topics.py:562`` ``window <= 0`` skips recording, and
  ``core.py:506`` ``max(0, int(raw))``): 0 disables the
  anti-repeat constraint, so any topic may repeat.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_ARENA_RESEARCHER_HOURS`` / ``NM_ARENA_INTERVAL_HOURS`` —
  cadences, not bounds.
* ``NM_ARENA_RESEARCHER_MAX`` / ``NM_ARENA_RESEARCHER_DEDUPE_DAYS``
  / ``NM_ARENA_TICK_BUDGET_S`` / ``NM_ARENA_SURVEY_BUDGET_S`` —
  0 falls back to the default (``loop.py:53-116``), not unlimited.
* ``NM_ARENA_RESEARCH_PAGES`` — ``max(1, min(…, 8))``
  (``core.py:160``); 0 means one page, not unlimited.
* ``NM_ARENA_ENABLED`` / ``NM_ARENA_BUILD`` — booleans.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: The default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
ARENA_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_ARENA_ANTI_REPEAT_WINDOW",
        10,
        "most recent topics excluded from resampling (0 = repeats allowed)",
        False,
    ),
)

for _env, _default, _what, _protective in ARENA_CAPS:
    from ...core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="arena", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
