# Missions department (wave-9 spine)

Missions are the long-running autonomous goals that survive
process death: durable store, dependency-aware runner, budgets,
checkpoints, idempotency, approval gates, acceptance/delegation
verification, compensation, reflection, golden missions, render
queue, progress surfaces, os wiring. Wave-9 gave it the
department corporation around the specialists:
`nomorals/missions/department.py`.

## What the audit found

- **No department-learning wiring.** Done and failed missions
  taught the shared learning organs nothing through the contract.
- **`resume_all` was serial.** On startup the whole interrupted
  fleet resumed one mission at a time: one long mission starved
  every other interrupted mission behind its entire run — a slow
  queue at the exact moment boot recovery needs speed.
- **Health watchdog truncated its scan.** `MissionRunner.health`
  broke out of the loop at the display `limit`, so a stuck
  mission past that position was invisible and health reported
  fine while missions rotted.
- No unified health/metrics/QA/doctor surface, no standalone proof
  (no `__main__` anywhere in the package).

## The department organ

- **Specialist registry** — 8 named sub-departments covering all
  10 modules and 32 capabilities; QA checks coverage against disk.
- **Pipeline** — `MissionPipeline` on priority lanes: parallel
  across the fleet, per-mission FIFO (one mission never overlaps
  itself), higher mission `priority` first, reserved owner lane,
  aging so low-priority missions finish, backpressure.
  `resume_parallel()` is the fleet-resume path
  `MissionRunner.resume_all` now rides: input order preserved,
  one bad row isolated + logged + recorded errored, the rest
  still resume.
- **Health** — scans the whole fleet; `limit` caps only the
  returned `active` page, `stuck`/`total_active`/`truncated`
  are complete.
- **Learning, true labels** — via
  `nomorals.core.department_learning.record_outcome("missions", …)`:
  done = success, failed/errored = failure, approval denied /
  owner-cancelled = denied (access-path, never incompetence,
  never success), approval granted = permission (never success;
  the resumed run grades itself), paused-for-approval = pending,
  stale = failure. Wired at: runner `_finish`, `approve`/`deny`,
  `_pause_for_approval`, fleet resume, render stages (success /
  errored / budget-exhausted). `learning_stats()` consumes stats
  + evolution targets back. Fail-open everywhere.
- **Sizing** — profile-aware widths, capability set identical on
  every profile. Owner pins `NM_MISSIONS_WORKERS`,
  `NM_MISSIONS_OWNER_RESERVE`, `NM_MISSIONS_RESUME_WORKERS` win
  without limit.

## Standalone proof

```sh
python -m nomorals.missions.department self-test
python -m nomorals.missions.department speed-proof
python -m nomorals.missions.department fairness
# health|metrics|learning|qa|doctor|specialists|demo
```

Machinery-only fakes: no network, credentials, or model calls.
Speed proof saturates the fleet lanes and measures owner wait;
fairness proof shows low-priority missions complete and one
mission never overlaps itself.

## Surface spec (for the coordinator)

Registry/CLI wiring is the coordinator's; this department did not
edit the registry or cmdline dispatch.

- Tool: `missions_department`, entrypoint
  `nomorals.missions.department.run_missions_department`
  (accepts `runner=`/`store=` for fleet health), actions
  `health|metrics|learning|qa|doctor|specialists|self-test|
  speed-proof|fairness|demo`. Spec dict: `department.TOOL_SPEC`.
- Proposed CLI: `nm missions department <action>`.
- Env: `NM_MISSIONS_WORKERS`, `NM_MISSIONS_OWNER_RESERVE`,
  `NM_MISSIONS_RESUME_WORKERS`.

Truly free: nothing here filters what goal the owner sets.
Budgets, approval gates and acceptance criteria are the owner's
own controls, preserved exactly.
