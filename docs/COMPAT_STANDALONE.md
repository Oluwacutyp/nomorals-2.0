# compat department — standalone corporation

The compat department (`nomorals/compat/`) is the complete
optional-dependency corporation: feature registry covering every
optional extra declared in pyproject (purpose, install hint,
pure-stdlib fallback each), external-binary registry, cached probe
pipeline (`available` / `which` / `feature_version`), safe loader
(`load_optional` / `require`, broken installs isolated), feature
report census (`feature_report` / `report_as_text` /
`native_section`, rendered by `nm doctor`), parallel census lanes
(`probe_all`, per-key ordered, error-isolated), owner registration
(`register_feature` / `register_binary`, unlimited), cache recovery
(`refresh_caches` after a mid-session install), metrics/health,
department-learning wiring, QA gate and standalone proof. It is
optional-dependency detection, not Python-version compatibility.

Run it alone, no live system, credentials or network:

```bash
python -m nomorals.compat          # demo proof (serial vs parallel census)
python -m nomorals.compat doctor   # QA gate + health JSON
python -m nomorals.compat health   # health/status JSON
python -m nomorals.compat json     # proof as JSON
python -m nomorals.compat report   # human feature report
```

Speed: cached probes answer immediately and a single owner probe
never queues behind a census. The full census fans out on lanes
sized by the profile-aware runtime tune; `NM_COMPAT_WORKERS` /
`workers=` is an unlimited owner override (`0` = sized to the
work). Capability is invariant across profiles — the same full
registry is probed everywhere; only lane width adapts.

Learning: probe/load/report outcomes record into
`core.department_learning.record_outcome("compat", ...)` under true
labels — present/loaded is success, missing is `denied`
(access-path slice, never incompetence), a broken install is
`errored` failure. State: probe caches (hot, refreshable) plus the
shared `$NM_HOME/department_learning` journal+snapshot ledger with
recovery; no parallel store.

Truly free: compat reports and accelerates; it never gates the
owner, every consumer keeps a stdlib fallback, and the owner may
register anything. See `nomorals/compat/README.md` and
`docs/DEPENDENCIES.md`.
