"""Registered caps for the search package — no hard caps.

The ``NM_SEARCH_*`` knobs were already env-driven at their call
sites (``nomorals/search/federated.py``, ``web.py``); this table
only registers the ones whose 0 means unlimited, so they show up
in the caps-status view (``/core caps``, ``nm core caps``).
Registration only — call sites keep their own resolution, so
behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* BACKEND_MAX_RESULTS (``web.py:139``): ``cap > 0`` guard —
  0 = unlimited (the API's own cap still applies server-side).
* PARALLEL_WORKERS (``federated.py:506``): ``_workers <= 0``
  searches every searchable source — 0 = unbounded.
* PROBE_BUDGET_S (``federated.py:461``): ``_budget > 0`` else the
  phase deadline is infinity — 0 = no phase budget.
* PROBE_TIMEOUT_S (``federated.py:411``): ``_env_probe >= 0``
  overrides; 0 makes the per-probe timeout the whole remaining
  phase (``:472`` "no per-probe deadline"). The default -1 means
  "use the caller's probe_timeout_s".
* PER_SOURCE_MULT (``federated.py:445``): ``_mult <= 0`` fetches
  ``max(limit, 1_000_000)`` — 0 = fetch all. A multiplier in
  form, but 0 explicitly lifts the per-source fetch bound.
* SNIPPET_CHARS / TITLE_CHARS (``web.py:540``): ``> 0`` guards —
  0 = unlimited.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_SEARCH_FANOUT`` / ``NM_SEARCH_FUSION`` — mode strings
  (``local`` / ``local-web`` / ``all``; ``legacy`` / ``rrf``).
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
#: PROBE_BUDGET_S is protective: it is the guard that stops one
#: hung probe phase eating the whole call (the 2026-11-11 900 s
#: wall kill, ``federated.py:448``).
SEARCH_CAPS: tuple[tuple[str, int | float, str, bool], ...] = (
    (
        "NM_SEARCH_BACKEND_MAX_RESULTS",
        0,
        "most results a web backend returns (0 = unlimited)",
        False,
    ),
    (
        "NM_SEARCH_PARALLEL_WORKERS",
        8,
        "most sources searched in parallel (0 = all searchable)",
        False,
    ),
    (
        "NM_SEARCH_PROBE_BUDGET_S",
        30.0,
        "seconds the probe phase may take overall (0 = no budget)",
        True,
    ),
    (
        "NM_SEARCH_PROBE_TIMEOUT_S",
        -1.0,
        "seconds per source probe (0 = no deadline; -1 = caller's default)",
        False,
    ),
    (
        "NM_SEARCH_PER_SOURCE_MULT",
        2.0,
        "overfetch multiplier per source (0 = fetch all)",
        False,
    ),
    (
        "NM_SEARCH_SNIPPET_CHARS",
        1200,
        "most chars kept per result snippet (0 = unlimited)",
        False,
    ),
    (
        "NM_SEARCH_TITLE_CHARS",
        300,
        "most chars kept per result title (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in SEARCH_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="search", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
