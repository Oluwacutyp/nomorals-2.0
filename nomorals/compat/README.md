# compat — the optional-dependency department

"Is X installed, what version, and what happens if it isn't?" — as a
complete corporation, not one flat module. (Not Python-version
compatibility; see the package docstring.)

## Surface

- Python API: `from nomorals.compat import available, which,
  load_optional, require, feature_report, report_as_text,
  native_section, detect_optional_dep, feature_version,
  register_feature, register_binary, unregister_feature,
  unregister_binary, refresh_caches, probe_all, compat_health,
  metrics, learning_stats, qa_self_check, self_proof`.
- CLI / standalone: `python -m nomorals.compat
  [demo|doctor|health|json|report]`. `nm doctor` renders
  `feature_report` + `native_section` for the owner.

## Specialists

Feature registry (every optional extra in pyproject, each with
purpose, install hint and pure-stdlib fallback), binary registry,
cached probe pipeline (`available`/`which`/`feature_version`, once
per name until refresh), safe loader (broken installs isolated,
never raise), report census, parallel census lanes
(`department.py`), metrics/learning, corporation organ (QA gate,
standalone proof).

## Speed / lanes

Cached probes answer immediately — a single owner probe never queues.
The full census (`probe_all`) fans out on parallel lanes sized by
the profile-aware runtime tune; `NM_COMPAT_WORKERS` / `workers=` is
an unlimited owner override (`0` = sized to the work). Capability
is invariant across profiles: same full registry probed everywhere;
only lane width adapts.

## Learning

Probe/load/report outcomes record into
`core.department_learning.record_outcome("compat", ...)` under true
labels: present/loaded = success, missing = `denied` (access-path
slice, never incompetence), broken install = `errored` failure.
`learning_stats()` consumes stats + evolution targets back.
Fail-open: learning never breaks probing.

## State / recovery

Probe caches are hot state; `refresh_caches()` recovers instantly
after a mid-session install (no restart, no stale `available=False`).
The durable ledger is the shared `$NM_HOME/department_learning`
journal+snapshot store. No parallel store.

Truly free: the department reports and accelerates; it never gates
the owner, every consumer keeps a stdlib fallback, and the owner may
register anything and override every width.
