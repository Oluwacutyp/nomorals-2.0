# power — the battery/thermal-aware scheduling department

Heavy work waits for good power, as a complete corporation:
battery/thermal monitor with degradation ladder, light/medium/
heavy power classes, tier shedding, subsystem budgets,
WorkManager-style constraints, durable deferral with jittered
backoff, anti-starvation escalation, generation-fenced claims,
energy ledger, and the 5-minute tick that names what is waiting
and why.

## The invariant

Battery/thermal/profile state adapts **scheduling only** — lane
widths, class/tier timing, deferral. It never cuts capability,
never drops a task, and never filters what the owner runs.
Deferred is not dropped: escalation (deferral count / deadline)
and owner force (`force` / `force_heavy`, env pins) always reopen
the gate. Capability is identical at every degradation level and
on every profile.

## Surface

- Python API: `from nomorals.power import PowerMonitor,
  PowerAwareScheduler, run_power_tick_once, shared_scheduler,
  local_sampler` plus lazy department names `PowerPipeline,
  dispatch_many, department_status, doctor, health,
  learning_stats, metrics, qa_self_check, self_test, speed_proof,
  capability_matrix, power_sizing, synthetic_monitor`.
- Tool: `power` (existing live actions) plus `power_department`
  (`health|metrics|learning|qa`); wider actions in
  `department.TOOL_SPEC` dispatch via `run_power_department`.
- CLI / standalone: `python -m nomorals.power
  [doctor|capabilities|status [LEVEL]|batch|stats|self-test|demo|
  speed-proof|qa]` — synthetic samplers + temp DBs, never the live
  box unless `--live`.

## Specialists

Config, monitor (injected sampler; psutil → sysfs power-supply +
thermal), scheduler (fair poll across flowing classes — a light
backlog cannot starve heavy work power currently allows), tick
jobs, backoff, energy ledger, error taxonomy, telemetry,
pipeline, learning/QA. The registry in `department.py` covers
every module; QA verifies ownership and coverage.

## Speed / lanes

Batch dispatch/status work fans out on priority lanes
(`core.lanes.PriorityLaneExecutor`): per-key FIFO, reserved
owner-interactive lane, aging, backpressure.
`NM_POWER_DEPT_WORKERS` / `NM_POWER_DEPT_OWNER_RESERVE` are
unlimited owner overrides that win even under degradation.
Monitor, energy ledger, backoff and claim state are thread-safe
for the parallel lanes.

## Learning

Every outcome records into
`core.department_learning.record_outcome("power", ...)` under its
true label (errored=failure, denied=access-path, stale=failure,
permission never success), fail-open. Owner can disable with
`NM_POWER_DEPT_LEARNING=off`.

Truly free: power state schedules work in time; it never
moralises or gates what the owner runs.
