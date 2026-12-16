"""Registered caps for the skills package — no hard caps.

The ``NM_SKILL_*`` knobs were already env-driven at their call
sites (``nomorals/skills/manifest.py`` ``env_cap``,
``filebook.py``, ``bench.py``); this table only registers the
ones whose 0 means unlimited, so they show up in the caps-status
view (``/core caps``, ``nm core caps``). Registration only —
call sites keep their own resolution, so behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* Every ``manifest.env_cap`` knob (``manifest.py:77``): ``0``
  returns ``None`` = unlimited — covers MAX_DESCRIPTION,
  MAX_LICENSE, MAX_OWNER, MAX_RETRIES, MAX_TAGS.
* BENCH_WINDOW (``bench.py:117``): 0 returns SQLite's no-limit
  ``-1`` — 0 = unlimited.
* BUNDLE_FILES (``filebook.py:156``): 0 = all files listed.
* ROUTE_LIMIT (``filebook.py:74``): 0 = unlimited (``None``).

Note on defaults: the enforcement-point defaults below are the
ones the call sites use (``env_cap`` fallbacks). They differ
from the ``SkillsSettings`` dataclass defaults in
``nomorals/core/config.py`` (e.g. settings ``max_retries`` is 2,
the manifest fallback is 10) — the call sites, not the settings
object, are what enforce, so the call-site values are registered.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_SKILL_PROMOTE_AFTER`` — a threshold (successes needed);
  0 means "promote on the first success", not unlimited.
* ``NM_SKILL_ALLOW_ENV`` — an on/off boolean.
* ``NM_SKILL_TEST_WORD`` — no production code reads it; it only
  appears in ``tests/test_skills_standalone.py`` as a fixture.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
SKILL_CAPS: tuple[tuple[str, int, str, bool], ...] = (
    (
        "NM_SKILL_BENCH_WINDOW",
        500,
        "most recent bench outcomes the verdict reads (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_BUNDLE_FILES",
        200,
        "most files listed in a skill bundle (0 = all)",
        False,
    ),
    (
        "NM_SKILL_MAX_DESCRIPTION",
        200,
        "most chars in a skill description (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_MAX_LICENSE",
        64,
        "most chars in a skill license field (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_MAX_OWNER",
        128,
        "most chars in a skill owner field (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_MAX_RETRIES",
        10,
        "most automatic re-runs of a failed skill step (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_MAX_TAGS",
        16,
        "most tags on a skill (0 = unlimited)",
        False,
    ),
    (
        "NM_SKILL_ROUTE_LIMIT",
        3,
        "most skills routing offers per task (0 = unlimited)",
        False,
    ),
    # Slice 32: the bughunter dashboard script's findings cap. The
    # script runs standalone (it cannot import the registry), so it
    # reads the knob itself at call time in run_scan; the spec lives
    # here so the caps-status view sees it.
    (
        "NM_SKILLS_DASHBOARD_MAX_FINDINGS",
        5000,
        "most findings in one bughunter dashboard scan (0 = unlimited)",
        False,
    ),
)

for _env, _default, _what, _protective in SKILL_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="skill", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
