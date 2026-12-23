"""Registered caps for the context package — no hard caps.

The ``NM_CONTEXT_*`` knobs were already env-driven at their call
sites (``nomorals/context/engine.py`` ``_env_cap`` /
``_resolve_cap``, ``budget.py``, ``cache.py``, ``snapshots.py``);
this table only registers them so they show up in the caps-status
view (``/core caps``, ``nm core caps``). Registration only — call
sites keep their own resolution, so behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 21):

* ``_capped`` / ``_capped_text`` (``engine.py``): 0 = unlimited —
  covers GOALS_MAX, OUTPUTS_KEPT, OUTPUT_CHARS,
  ARTIFACT_SUMMARY_CHARS, PROJECT_ENTRIES_MAX, PROJECT_VALUE_CHARS.
* ECHO_MAX_TOKENS (``engine.py:852``): ``cap > 0`` guard.
* SKILLS_ROUTE_LIMIT (``engine.py:919``): 0 = unlimited (routed
  with a bound larger than any library).
* CACHE_BREAKPOINTS (``cache.py``): 0 = a breakpoint after every
  stable block.
* ALLOCATION_FLOOR (``budget.py``): 0 disables the floor.
* SNAPSHOT_KEEP (``snapshots.py``): 0 = nothing pruned.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE21.md):

* ``NM_CONTEXT_COMPACT_KEEP_LAST_N`` — 0 keeps nothing verbatim
  (``engine.py`` compact docstring), not unlimited.
* ``NM_CONTEXT_COMPACT_SUMMARY_TOKENS`` — 0 means "auto" (a quarter
  of the older span, min 64 tokens), not unlimited.
* ``NM_CONTEXT_BRAIN_BUDGET`` — a mode string (``compress`` / …),
  not a bound.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the finite value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
CONTEXT_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_CONTEXT_ALLOCATION_FLOOR",
        16,
        "minimum tokens allocated to a context section (0 = no floor)",
        False,
    ),
    (
        "NM_CONTEXT_CACHE_BREAKPOINTS",
        4,
        "most cache breakpoints planned (0 = after every stable block)",
        False,
    ),
    ("NM_CONTEXT_GOALS_MAX", 8, "most mission goals shown (0 = unlimited)", False),
    (
        "NM_CONTEXT_SKILLS_ROUTE_LIMIT",
        2,
        "most skills routed per mission query (0 = unlimited)",
        False,
    ),
    (
        "NM_CONTEXT_OUTPUTS_KEPT",
        3,
        "most prior outputs kept in the mission section (0 = unlimited)",
        False,
    ),
    ("NM_CONTEXT_OUTPUT_CHARS", 200, "most chars kept per prior output (0 = unlimited)", False),
    (
        "NM_CONTEXT_ARTIFACT_SUMMARY_CHARS",
        240,
        "most chars kept per artifact summary (0 = unlimited)",
        False,
    ),
    (
        "NM_CONTEXT_ECHO_MAX_TOKENS",
        200,
        "most tokens kept in the key-facts echo (0 = unlimited)",
        False,
    ),
    (
        "NM_CONTEXT_PROJECT_ENTRIES_MAX",
        8,
        "most project state entries shown (0 = unlimited)",
        False,
    ),
    (
        "NM_CONTEXT_PROJECT_VALUE_CHARS",
        160,
        "most chars kept per project state value (0 = unlimited)",
        False,
    ),
    ("NM_CONTEXT_SNAPSHOT_KEEP", 10, "most context snapshots kept on prune (0 = keep all)", False),
    (
        "NM_CONTEXT_BUDGET_TOKENS",
        12000,
        "capability-invariant context budget tokens, same on every "
        "profile (0 = the 12000 invariant; owner may raise without limit)",
        False,
    ),
    (
        "NM_CONTEXT_WORKERS",
        0,
        "parallel context-build lane width (0 = runtime tune sizing; "
        "scheduling only, never capability)",
        False,
    ),
)

for _env, _default, _what, _protective in CONTEXT_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="context", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
