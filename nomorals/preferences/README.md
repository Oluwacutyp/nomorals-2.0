# preferences — the learned-taste department

Cross-domain taste as a complete corporation, not a pile of
modules: descriptor store, adapter registry, real domain
adapters, feedback (signals in, ranking out), the reader hook
music/search consume, the one service surface, env config/caps —
with a specialist registry, parallel pipeline lanes,
learning/evolution, metrics, doctor and standalone proof around
them.

## Surface

- Python API: `from nomorals.preferences import PreferenceStore,
  record_signal, suggest, rank_candidates, PreferencesService`
  (specialists, eager) plus department names
  `PreferencesPipeline, batch_rank, batch_record, teach_and_rank,
  department_status, doctor, learning_stats, metrics,
  qa_self_check, self_test, speed_proof` (lazy).
- Tool: `preferences` with existing actions `status | list |
  show | like | dislike | record | rank | signals | learn |
  clear`, plus department actions specified in
  `department.TOOL_SPEC` for the coordinator to wire:
  `department_status | health | metrics | learning |
  capabilities | teach_rank | batch | qa | demo | speed_proof`
  (handler
  `nomorals.preferences.department.run_preferences_department`).
  `preferences_department` tool: `health | metrics | learning |
  qa`.
- CLI / standalone: `python -m nomorals.preferences
  [doctor|capabilities|teach-rank|batch|stats|self-test|demo|
  speed-proof|status|qa]`.
- Composed query (wave 229): `preferences_query` — 27 actions
  (status/home/actions/list/search/show/weights/signals/adapters/
  capabilities/config/health/metrics/learning/department/qa/doctor
  reads paged, creating nothing; like/dislike/record/rank/
  reader_rank/score/learn/clear/batch_record/batch_rank POST-only)
  behind `GET/POST /v1/devon/preferences`, with the brain tool,
  `nm prefs` CLI and `/prefs` chat board delegating to it.
  Validation before the store; ambiguous domain/axis prefixes
  named; corrupt JSON quarantined by name, corrupt SQLite named
  and left untouched; per-person scoping fail-closed.

## Specialists

Taste-store, adapter-registry, domain-adapters
(music/media/search/books + passthrough food/travel/games/news),
feedback, reader, service, config-caps, pipeline operations,
learning-evolution, quality assurance. The registry in
`department.py` declares each unit's capabilities, backend chain
and entry point; QA verifies every capability is owned.

## Speed / lanes

Batch teaching/ranking fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent jobs in
parallel, per-person-domain FIFO (signal order preserved, one
person never overlaps itself), a reserved owner-interactive
lane background batches can never starve, aging, backpressure.
Weights are fetched once per ranking (never per candidate); a
signal applies in one transaction, not one commit per axis.
`NM_PREFERENCES_WORKERS` / `NM_PREFERENCES_OWNER_RESERVE` are
unlimited owner overrides. Capability is invariant across
profiles; only lane width adapts.

## Learning

Two loops, one system: taste weights learn from the owner's
signals (approve/disapprove, per person), and every operation
outcome — success AND failure — records into
`core.department_learning.record_outcome("preferences", ...)`
under its true label (errored=failure, denied=access-path,
stale=failure, permission never success), wired into
`record_signal`, `suggest` and `rank_candidates`.
`learning_stats()` consumes stats + evolution targets back.
Fail-open; owner can disable with `NM_PREFERENCES_LEARNING=off`.

## State / recovery

The durable store stays the truth: SQLite (WAL + busy-timeout,
per-person isolation, atomic weight increments) / JSON (atomic
save, corrupt-file backup recovery) / sidecar-port seam. A
fresh store scores everything 0 and preserves caller order —
taste is never invented. Reader mode (boost/filter/off) and all
`NM_PREFS_*` knobs are the owner's, limits unlimited by default.

Truly free: no taste is baked in and nothing is filtered or
moralised — descriptors name axes only; all weights are learned
from the owner's own signals.
