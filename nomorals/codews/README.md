# codews — the code workspace department

The repo object and its neighbouring organs as a complete
corporation, not a pile of modules: git workspace, patch
review/apply/edit-blocks, test/build runners, the computational
ladder (exact stdlib → sympy → WolframAlpha), shell explainer +
man corpus, text-format core — with a specialist registry,
parallel pipeline lanes, learning/evolution, metrics, doctor and
standalone proof around them.

## Surface

- Python API: `from nomorals.codews import CodeWorkspace,
  apply_patch, run_tests, compute_answer, explain_command,
  transform` (specialists, eager) plus department names
  `CodewsPipeline, batch_jobs, run_job, workspace_snapshot,
  department_status, doctor, learning_stats, metrics,
  qa_self_check, self_test, speed_proof` (lazy).
- Tool: `code_workspace` with existing actions `status |
  branches | diff | log | commit | patch_review | patch_apply |
  test | build`, plus department actions specified in
  `department.TOOL_SPEC` for the coordinator to wire:
  `department_status | health | metrics | learning |
  capabilities | compute | batch | snapshot | transform | review |
  explain | qa | demo | speed_proof` (handler
  `nomorals.codews.department.run_codews_department`).
  `codews_department` tool: `health | metrics | learning | qa`.
- CLI / standalone: `python -m nomorals.codews
  [doctor|capabilities|compute TEXT|batch|snapshot ROOT|stats|
  self-test|demo|speed-proof|status|qa]`.

## Specialists

Workspace-git, patch, runner, compute, wolfram, explain,
man-corpus, textfmt, pipeline operations, learning-evolution,
quality assurance. The registry in `department.py` declares each
unit's capabilities, backend chain and entry point; QA verifies
every capability is owned and every module is covered.

## Speed / lanes

Batch jobs fan out on priority lanes
(`core.lanes.PriorityLaneExecutor`): independent jobs in
parallel, per-key FIFO (one chat/repo never overlaps itself), a
reserved owner-interactive lane background batches can never
starve, aging, backpressure. Workspace snapshots run
status/branches/log as parallel git reads; man-corpus ingest
parses pages in parallel outside the DB transaction; stack
detection prunes vendor trees and never spawns a pytest probe.
`NM_CODEWS_WORKERS` / `NM_CODEWS_OWNER_RESERVE` are unlimited
owner overrides. Capability is invariant across profiles — same
organs on Termux as on a workstation; only lane width adapts.

## Learning

Every outcome — success AND failure — records into
`core.department_learning.record_outcome("codews", ...)` under
its true label (errored=failure, denied=access-path,
stale=failure, permission never success), wired into the real
operations: compute, patch apply/edit-blocks, test/build runs,
explain, textfmt transform. `learning_stats()` consumes stats +
evolution targets back. Fail-open; owner can disable with
`NM_CODEWS_LEARNING=off`.

## State / recovery

Durable stores stay the truth: explanations JSON (thread-safe,
atomic save, corrupt-file backup recovery), man corpus
SQLite/FTS5. Circuit breakers + retry/backoff + honest fallback
chains guard the injectable seams (Wolfram fetcher, tldr/help
fetchers, prettier); a missing AppID/sympy/prettier is named,
never faked.

Truly free: nothing filters or moralises what the owner
computes, patches, explains or runs; controls are owner
sovereignty, reliability and path-escape defence.

Parity surface (wave 289): `nomorals.codews.query` one
validated composition — catalog reads create nothing and
open no repo/execute nothing, caller content and writes
tenant+owner scoped POST-only at `GET|POST /v1/devon/codews`,
`python -m nomorals.codews` CLI (legacy doctor|capabilities|
compute|batch|snapshot|stats|self-test|demo|speed-proof|
status|qa verbs preserved), plain `codews <verb>`, brain
`codews_department` parity delegation. Tap walk:
`python -m nomorals.codews actions` →
`python -m nomorals.codews status --home ~/.nomorals` →
`python -m nomorals.codews compute "0.1 + 0.2" --json-out`.
Tested+pushed, not live-proven.
