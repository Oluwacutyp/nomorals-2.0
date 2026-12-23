# Department Learning Contract

Every department learns from success **and** failure, through one
shared contract — no department invents its own counters, and none
learns nothing. This is the organ that closes the systemic
`learning_evolution = 0` the department grading studio found.

Module: `nomorals/core/department_learning.py`
Schema: `nomorals.core.department_learning/v1`

## The contract (stable API)

```python
from nomorals.core.department_learning import (
    record_outcome, department_learning_stats)

record_outcome("vision", "describe_image", True, latency_ms=812)
record_outcome("vision", "describe_image", False,
               detail="provider timeout")
stats = department_learning_stats("vision")
```

```python
record_outcome(department: str, action: str, success: bool, *,
               detail: str = "", latency_ms: float | None = None,
               status: str | None = None) -> dict
department_learning_stats(department: str) -> dict
```

- `record_outcome` is fast and fail-open: it updates in-memory
  per-department counters and enqueues a journal record for a
  background writer. It never blocks the caller on disk or the
  main database, and never raises into department work.
- `department_learning_stats` returns graded counts, success rate,
  Wilson bound, verdict (`unknown` below 8 graded outcomes, then
  `strong` / `weak` / `failing` — the living-learning ruler),
  access-path counts, latency mean/p95/max, per-action breakdown,
  failure shapes, recent failures, and evolution priority.
  An unknown department returns honest zero stats (`known: False`).

Richer API: `record_outcomes(batch)`, `arecord_outcome` (async),
`all_department_stats()`, `weakest_departments(limit)`,
`evolution_targets(limit, department=None)`, `classify_outcome`,
`health()`, `metrics()`, `qa_self_check()`, `flush()`, `compact()`,
`clear(department=None)` (owner override), `configure(...)`,
`register_forward_hook(hook)`, `register_tool(registry)`.

## True labels

Every outcome teaches under its true label — the same ruler
living-learning grades by:

| Label | Meaning | Graded as |
|---|---|---|
| `success` | work finished well | success |
| `failure` / `errored` | work ran and failed / raised | failure |
| `denied` | route blocked, department never tested | access path only |
| `stale` | pending past its life / abandoned | failure |
| `permission` | permission granted, no work outcome yet | access path only — **never success** |
| `pending` | fresh, no outcome yet | recorded, ungraded |

Callers who know the shape pass `status=` (`"denied"`, `"errored"`,
`"stale_pending"`, `"permission"`, `"pending"`, …); otherwise the
label is classified from `success` + `detail`. An explicit status
wins over the flag: `record_outcome(d, a, True, status="denied")`
is an access-path outcome, not a success.

## One system, no parallel truth

The ledger is the intake; the existing organs remain the brain:

- Graded outcomes forward (background, batched, fail-open) through
  a registered hook into living-learning's store as the same
  `cog_trajectories` rows `living_learning.record_action` writes:
  `task_kind='action:department:<department>'`,
  `capability=<department>`, `tool=<action>`. Denied outcomes
  forward as `action:department_access:<department>` (the
  `tool_access` shape). Permission/pending never forward — no work
  outcome exists yet.
- Core is L1 and imports nothing outside `nomorals.core`, so the
  bridge lives with cognition. Runtime wiring is one line at the
  composition root:

  ```python
  from nomorals.cognition.department_learning_bridge import install
  install(context)   # or install(db); install() resolves
                     # $NM_HOME/nomorals.db only if it exists
  ```

  The main database is never created unbidden. Until a hook is
  installed, outcomes still journal and grade locally, and
  `metrics()["forward_unwired"]` says so honestly.
- The bridge's `evolution_targets()` merges per-department targets
  with `failure_digest.evolution_targets()` on failure-digest's own
  priority formula, sources tagged, so one ranking serves the
  evolution organs.

## Store, speed, recovery

- Durable store: `$NM_HOME/department_learning/journal.jsonl`
  (append-only) + `snapshot.json` (compaction). Recovery replays
  snapshot + journal; corrupt lines are counted and skipped.
- Per-department locks: recording for vision never waits on wiki,
  and no caller waits on the journal writer (unbounded queue,
  batched appends, depth/high-water are metrics).
- A reader/writer gate makes snapshot compaction exact: no
  outcome recorded during compaction is double-counted or lost.
- Sizing adapts, capability never does: `NM_DEPT_LEARNING_BATCH`,
  `NM_DEPT_LEARNING_COMPACT_AT` (`0` = unlimited journal),
  `NM_DEPT_LEARNING_FSYNC`. No profile disables learning or caps
  what may be recorded. The owner can override everything,
  including `clear()`.

## Standalone proof + CLI

```bash
python -m nomorals.core.department_learning          # self-proof, isolated home
python -m nomorals.core.department_learning stats --department vision
python -m nomorals.core.department_learning weakest
python -m nomorals.core.department_learning targets
python -m nomorals.core.department_learning record --department vision \
    --action-name describe --success
python -m nomorals.core.department_learning health
python -m nomorals.core.department_learning qa
```

## Department grading

`learning_evolution` in `nomorals/godtier/departments.py` is
measured from **real wiring**, not presence: AST evidence of
`record_outcome` / `record_action` call sites, contract imports,
success **and** failure branches (literal flags / except-handler
recording), and stats/target consumption. Keyword mentions alone
are capped at a quarter of the dimension and flagged
`learning-keywords-only`; success-only recording is flagged
`failure-outcomes-not-recorded`.

Re-run department grading with one command:

```bash
python -m nomorals.godtier.departments weakest --limit 15
# add live ledger evidence (reads $NM_HOME):
python -m nomorals.godtier.departments weakest --limit 15 --learning-stats
# one department, full dimension evidence:
python -m nomorals.godtier.departments department --name vision
# machine-readable:
python -m nomorals.godtier.departments json --limit 15
```

Default grading is deterministic and offline for a given tree;
`--learning-stats` is the opt-in live-evidence mode.

## Tool surface

`register_tool(registry)` registers a `department_learning` tool
(actions: `stats`, `weakest`, `targets`, `record`, `health`,
`qa`). It is deliberately not wired into the shared registry from
inside this organ — the registry's owner calls `register_tool`
once, or wraps `TOOL_SPEC`.
