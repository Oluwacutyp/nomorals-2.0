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

## Wave 13 completion
Version probing is distribution-metadata only (import->dist name
registry; never imports a heavy optional module to ask its version;
owner `allow_import=True` opts in), with `version_status` reporting
`ok|too_old|unknown|absent` against an owner `min_version` floor.
`binary_version` probes `--version` with an owner timeout
(`NM_COMPAT_BINARY_TIMEOUT`, 0 = unlimited). `load_optional_detailed`
distinguishes missing (denied) from broken (errored); `require`
says which. Probing never raises (dotted module, missing parent).
`refresh_caches` invalidates import-system caches so a mid-session
install is seen. `feature_report` runs on the parallel census lanes.
Registry mutation is lock-guarded against concurrent census probes.

## Wave 14 completion
Two specialists joined the corporation: `snapshot.py` (durable census
history — schema-versioned store, atomic write, v0 migration, corrupt
quarantine, gained/lost/changed diff, parallel `diff_many`; owner
override `NM_COMPAT_SNAPSHOT`) and `environment.py` (interpreter/
platform identity, env surface by name only, remediation plan with
stdlib fallbacks, readiness verdict complete/degraded-complete/
incomplete, parallel `report_many`). CLI: `python -m nomorals.compat
snapshot|history|environment|plan`; standalone
`python -m nomorals.compat.snapshot` / `.environment`.

## Wave 249 parity query
`query.py` is the one validated composition every surface delegates
to: `compat_query` / `compat_is_write` / `format_compat_query` with
paged catalog reads (status/home/actions/help/features/binaries/
specialists), organ reads (feature/binary/report/environment/
readiness/plan/history/diff/metrics/learning/health) that create
nothing, and POST-only writes (capture/prune/refresh/register/
unregister/load/qa/plain-words command). Served at
`GET/POST /v1/devon/compat`, delegated from
`python -m nomorals.compat <action> [flags]` (legacy no-flag
actions keep their shapes), the brain `compat_department` tool
(legacy health/metrics/learning/qa shapes preserved) and
`nm doctor`'s report. Garbage types, bare-string lists and
`"false"` truthiness are refused by name before any store touch;
a corrupt snapshot store is unavailable quarantined-by-name, never
silently emptied; symlinked stores are refused; blank `NM_HOME`
never resolves to the cwd; paths/env values/caller values are
never echoed at the endpoint.
