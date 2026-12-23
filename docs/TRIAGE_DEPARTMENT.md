# triage department (nomorals.triage) — the issue triage department

GitHub backlog triage (autocraft port) as a complete corporation,
not a pile of modules: mirror sync, duplicate detection, classify,
priority/work-rank, urgency, PR landability, owner decisions —
with a specialist registry, parallel pipeline lanes,
learning/evolution, metrics, doctor and standalone proof around
them.

## Surface

- Python API: `from nomorals.triage import TriageEngine,
  TriageStore, TriagePipeline, assess_issue, classify_many,
  urgency_rank, pr_assess_many, duplicates_many, triage_repos,
  department_status, doctor, learning_stats, metrics,
  qa_self_check, self_test, speed_proof` (lazy surface; importing
  the package pulls no scheduler/GitHub seams).
- Tool: `triage` with existing actions `track | untrack | repos |
  sync | triage | queue | item | duplicates | decisions | answer |
  apply | urgent | urgency | prstate | pr`, plus department
  actions specified in `department.TOOL_SPEC` for the coordinator
  to wire: `department_status | health | metrics | learning |
  capabilities | classify_batch | urgency_batch | pr_batch |
  duplicates_batch | stale_decisions | qa | demo | speed_proof`
  (handler `nomorals.triage.department.run_triage_department`).
  The hourly `__triage_sync__` tick is unchanged.
- CLI / standalone: `python -m nomorals.triage
  [doctor|capabilities|classify TITLE|batch|stats|self-test|demo|
  speed-proof|status|qa]`.

## Specialists

Intake-mirror, duplicates (TF-cosine candidates; grouping only on
a model verdict), classify (code rung → model → referee),
priority-rank (P0–P4 + reach + work rank), urgency points table,
PR assessment (landability truth table), decisions (owner scope
questions, exactly-once write audit), pipeline operations,
learning-evolution, quality assurance. The registry in
`department.py` declares each unit's capabilities, backend chain
and entry point; QA verifies every capability is owned.

## Speed / lanes

Repos and items fan out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent repos in
parallel, per-repo FIFO (one repo never overlaps itself), a
reserved owner-interactive lane background syncs can never
starve, aging, backpressure. Classify / urgency / PR / duplicate
stages are parallel batch stages. `NM_TRIAGE_WORKERS` /
`NM_TRIAGE_OWNER_RESERVE` are unlimited owner overrides.
Capability is invariant across profiles; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("triage", ...)` under
its true label (errored=failure, GitHub-not-connected=denied
access-path, stale decision=failure, permission never success);
`learning_stats()` consumes stats + evolution targets back.
Fail-open. Owner can disable with `NM_TRIAGE_LEARNING=off`.

## State / recovery

The durable mirror store stays the truth: items, groups,
candidates, decisions, write audit — thread-safe for the lanes,
schema-versioned with migration, atomic save, corrupt-file
backup recovery (never a silent blank). Circuit breakers +
retry/backoff + code-rung fallback guard the GitHub/model seams;
an absent model is recorded unavailable, never fabricated.

Truly free: nothing filters what the owner tracks or decides; the
owner answers the scope questions, the department never invents a
verdict.
