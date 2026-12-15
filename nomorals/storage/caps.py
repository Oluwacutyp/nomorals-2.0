"""Registered caps for storage housekeeping — no hard caps.

The ``NM_STORAGE_HOUSEKEEPING_*`` retention knobs were already
env-driven at their call sites (``nomorals/storage/health.py``);
this table only registers the ones whose 0 means unlimited, so
they show up in the caps-status view (``/core caps``,
``nm core caps``). Registration only — call sites keep their own
resolution, so behaviour is unchanged.

0 semantics were verified per key at the enforcement point, not
assumed from the docstring (caps sweep, slice 22):

* QUEUE_RETENTION_SECONDS (``health.py:561``): ``retention == 0``
  skips the purge — 0 = keep forever.
* BLOB_TRASH_RETENTION_SECONDS (``health.py:580``): only empties
  trash when ``trash_retention > 0`` — 0 = never empty.
* ANALYTICS_EXPORTS_RETENTION_SECONDS (``health.py:618``): only
  purges when ``exports_retention > 0`` — 0 = never purge.

Deliberately NOT here (see docs/CAPS_SWEEP_SLICE22.md):

* ``NM_STORAGE_HOUSEKEEPING_BLOB_TMP_OLDER_THAN_SECONDS`` — an
  age threshold, not a bound: 0 purges *every* tmp file
  (``health.py:596``), the strictest setting, not unlimited.
* ``NM_STORAGE_HOUSEKEEPING_INTERVAL_SECONDS`` — a cadence
  (0 = off).
* ``NM_STORAGE_FTS`` and every ``NM_STORAGE_HOUSEKEEPING_*``
  boolean (``_KV_EXPIRED``, ``_DOCSTORE_EXPIRED``,
  ``_QUEUE_FINISHED``, ``_BLOB_TRASH``, ``_BLOB_ORPHANS``,
  ``_BLOB_TMP``, ``_FTS``, ``_ANALYTICS_EXPORTS``,
  ``_DB_OPTIMIZE``) — on/off switches, not bounds.
"""

from __future__ import annotations

#: (env key, default, description, protective).
#: Every default here is the value the call site already used;
#: 0 opts out of that bound at the enforcement point above.
STORAGE_CAPS: tuple[tuple[str, float, str, bool], ...] = (
    (
        "NM_STORAGE_HOUSEKEEPING_QUEUE_RETENTION_SECONDS",
        604800.0,
        "seconds finished queue rows are kept (0 = keep forever)",
        False,
    ),
    (
        "NM_STORAGE_HOUSEKEEPING_BLOB_TRASH_RETENTION_SECONDS",
        0.0,
        "seconds blob trash is kept before emptying (0 = never empty)",
        False,
    ),
    (
        "NM_STORAGE_HOUSEKEEPING_ANALYTICS_EXPORTS_RETENTION_SECONDS",
        0.0,
        "seconds analytics exports are kept (0 = never purge)",
        False,
    ),
)

for _env, _default, _what, _protective in STORAGE_CAPS:
    from ..core.limits import register_cap as _register_cap

    _register_cap(_env, _default, area="storage", what=_what, protective=_protective)
del _env, _default, _what, _protective, _register_cap
