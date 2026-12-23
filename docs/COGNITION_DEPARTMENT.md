# Cognition department

The system learns from everything it does. Specialists:
`trajectories` (outcome journal, decay-weighted slice stats,
rank/recommend in one query, failure clusters, fingerprint rules),
`thinking` (plan → act → reflect → remember, idempotent write-back),
`calibration` + `calibration_loop` (predicted-vs-actual, Brier,
abstention thresholds with stale-threshold recovery),
`living_learning` (journal → grade → lesson → policy; true labels:
errored/stale = failure, denied = access-path, permission never
success; idempotent lesson extraction), `failure_digest` /
`failure_kb` / `failure_loop` (clusters, ranked evolution targets,
fix proposals), `strategies` (transferable tactics, atomic verdicts),
`representation` / `action_registry` / `ledger_ext`, `surfaces`
(brain tool / chat / CLI), and the department-learning bridge into
the shared `core.department_learning` contract.

Corporation organ: `nomorals/cognition/department.py` — specialists
registry, catalog, health/doctor (parallel import probe + store
census), `dispatch_batch` on priority lanes (per-key FIFO, reserved
owner lane, aging, backpressure, error isolation), metrics,
department learning (success AND failure), `CognitionLedger`
atomic snapshot with migration + corrupt quarantine, QA self-check,
tool spec (`cognition_department`, coordinator registers it).

Standalone (throwaway DB, no network/credentials):

    python -m nomorals.cognition demo|doctor|health|json

Width: `NM_COGNITION_WORKERS` / `workers=` (0 = sized to the work);
profile-aware sizing adapts width only, never capability. The owner
rides the interactive lane and is never gated.
