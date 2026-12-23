# vCPU Farm — virtual cores, borrowing, and useful idle work (wave 15 F)

Stephanie's directives: *use vCPU and farms to assist systems with even
smaller threads, more space and lanes* — and then, correctly:
*vCPU always idle, what's the use.*

## Audit: why the vCPUs were idle (grep evidence, 2026-12-22)

- **Only one production consumer submitted to the Workspace farm:**
  chat turns via `ConversationRouter` → `Workspace.submit`
  (`nomorals/workspace/spawn.py:2402`, default-on `NM_VCPU_ROUTER`,
  built in `agents/partner/runtime.py:_conversation_router`).
  Chat is bursty: cores work during a turn, idle between messages.
- **`RuntimeVCPUAdapter` had zero production submitters** (only its
  own module, `agents/__init__` re-export, and tests).
- **`RemoteFarm` had no production submitters** either — lazily
  created by `Workspace.remote_farm()`, exercised by the workspace
  department self-check.
- **Everyone else bypasses the farm:** 132 `PriorityLaneExecutor(`
  constructions (per-department private pools) and ~190
  `ThreadPoolExecutor(` constructions across `nomorals/`.
- Idle metrics existed (`VirtualCPU.busy_fraction`,
  `Workspace.fleet_busy`, autoscale shrink after 45 s idle) but
  nothing *fed* the cores between turns, and no surface showed
  idle % with a reason. Capacity wasn't useless; it was unfed.

## Design

### Virtual cores on few physical threads (`core/lanes.py`)

`VirtualCPUFarm(physical_threads=N)` — N=1–2 serves/simulates a tiny
host. A `VirtualCore` is a runqueue + accounting, **no thread**:
one per group (`group:<id>`), department (`dept:<name>`), command
(`cmd:<name>`), created on demand, unbounded. 100 groups = 100+
virtual cores on 2 threads.

- **Scheduling:** stride (weighted-fair) pass per virtual core within
  priority bands (owner / standard / background / idle); aging
  promotes waiting work band-by-band (background caps below owner,
  idle caps at background) — no starvation, owner never jumped.
- **Work-stealing:** each virtual core has a home worker (locality);
  a worker with no same-band home work steals the global best job
  from a busier core. Skew balances across physical threads.
- **Time-slicing:** cooperative generator jobs run in `quantum_s`
  slices and requeue behind other cores — a long job on a 1-thread
  host never monopolises the thread.
- **Owner lane:** one parked reserved thread + ephemeral overflow
  threads when the owner submits while it's busy. Owner work is
  unbounded, never rejected by backpressure, never borrowed, and
  never waits behind farm/background/idle work — even at 1 thread.
  Thread accounting is honest (`physical + owner reserved +
  overflow` in stats).
- **Per-key FIFO** farm-wide (held across cooperative slices);
  different keys/cores never queue behind each other beyond physical
  width. **Backpressure per virtual core** (`LaneFull`).
- **Capability invariant:** `capability_manifest()` is identical at
  1 and 32 physical threads except the width number — same virtual
  cores, lanes, ordering, idle categories, owner guarantee. Only
  scheduling adapts; nothing designs down.
- **Honest limit:** Python threads share the GIL. Virtual cores
  multiply lanes/space and IO/cooperative concurrency, not raw CPU
  parallelism. CPU space comes from borrowing (below).

### Borrowing farm capacity (`workspace/remote_vcpu.py`)

`BorrowFarm(local_farm, peers=[...])` — a small host borrows
execution space transparently (plain `Future`) with honest route
accounting (`BorrowOutcome`: route/peer/attempts/deduped):

- Peers: mesh peers/shards via `remote_farm_peer(RemoteFarm)`
  (hub-envelope runners included), a local process pool via
  `process_pool_peer()` (real CPU beyond the GIL, lazily spawned),
  or any injected `runner(fn, args, kwargs, token)`.
- Borrow when local pending real work ≥ threshold (or forced) and a
  peer slot is free; per-peer `max_concurrent` backpressure; peer
  failures open a circuit (cooldown), work falls back local.
- **Peer death, exactly-once-ish:** `PeerDown` = provably never
  started → safe local re-run. Ambiguous failure → re-run only if
  idempotent or carrying a caller idempotency key (ledger dedupes a
  recorded completion); non-idempotent ambiguous work surfaces an
  error instead of duplicating side effects. Durable cross-machine
  exactly-once remains the mesh shard inbox's dedupe-by-msg_id.
- **No peers → honest local** (`borrowing_available=False`), same
  capability. Owner work is never borrowed. Per-key FIFO holds
  across routes (key-gated dispatch).

### Useful idle work (`agents/runtime_vcpu.py`)

`IdleWorkRegistry` + `RuntimeVCPUAdapter.submit_group /
submit_department / submit_command / submit_owner / submit_idle /
attach_to_context`. Idle jobs must be **labelled** (`prefetch`,
`indexing`, `evals`, `learning`, `cache_warming`, `speculative`)
and **cooperative** (generator) — unlabelled or non-preemptible
idle work is refused. They run only in otherwise-idle slices,
yield the moment real work waits (preemption counted), and every
busy second is accounted by category. No busywork for metrics.

Real idle jobs shipped: `file_index_idle` (walk + size/hash index,
yields per file), `module_warm_idle` (pre-import departments so
first commands don't pay import latency), `batch_idle` (evals /
learning / prefetch / speculative batches, one item per slice).
Registry `start()` re-runs interval jobs only while no real work
is pending.

### Utilization dashboard (`cmdline/commands/workspace.py`)

`nm workspace vcpu|util|idle` (handler), folded into
`nm workspace status`, and reachable today as
`nm workspace metrics vcpu`: fleet busy/idle %, per-core
tasks/queue, virtual cores on physical threads, idle-work seconds
and share of busy, steals, preemptions, borrow routes, and the
why-idle explanation. (Parser `choices` in `cmdline/parser.py`
predate `vcpu` — outside this worker's scope; one-line addition
there makes the bare verb parse.)

## Proof (tests/test_wave15_vcpu_farm.py, isolated env)

`env -i HOME=/tmp/w15f NM_HOME=/tmp/w15f/nm venv pytest -s` —
11 tests, all passing, plus existing `test_core_lanes`,
`test_remaining_tier0`, `test_workspace_vcpu_failures`,
`test_command_lanes`, `test_group_runtime_lanes` green.

Measured (this VM, simulated tiny hosts):

| Scenario | Result |
|---|---|
| 100 groups × 3 jobs (2 ms each), 2 physical threads, 102 vcores | 0.40 s total, wait p50 199 ms / p95 379 ms (all-at-once burst; bound is physical width, per-key FIFO exact), busy 80% |
| Owner latency, 1 thread saturated with background | **0.40 ms** |
| Owner overflow (2nd owner job, reserved lane busy) | < 0.2 s bound, ~ms actual, overflow counted |
| Skewed single vcore, 40 × 10 ms, 2 threads | 0.207 s (serial 0.40 s), worker jobs [20, 20], 20 steals |
| Aging | background job aged past standard band runs before later standard jobs; no starvation |
| Cooperative slicing, 1 thread | standard job completes mid-long-job; slices > 1 |
| **Utilization before idle work** | **busy 0.0% / idle 100.0%** |
| **Utilization after labelled idle indexing** (30 files) | **busy 81.3% / idle 18.7%**, idle-work 0.0021 s = 99% of busy, by-kind `idle:indexing` |
| Standard latency vs running speculative idle job, 1 thread | **1.13 ms**, preemptions counted, idle job still completes all 200 items |
| Borrow, 2 fake peers | 20/20 borrowed, each executed once |
| Peer death before start | local-fallback, executed exactly once |
| Idempotency key resubmit | deduped, executed once |
| Ambiguous failure, non-idempotent | error surfaced, **not** re-run |
| Process-pool peer / RemoteFarm mesh peer | borrowed, correct results |
| Capability 1 vs 8 threads | manifests identical except width; identical results |

## Remaining, honestly

- Departments still run private lane pools (132 sites) — migrating
  them onto virtual cores is per-department work beyond this scope;
  the adapter/registry/dashboard are the on-ramp, and chat turns
  already ride the Workspace farm.
- `nm workspace vcpu` needs the one-line parser-choices addition
  (outside scope); `metrics vcpu` and `status` work today.
- Borrowed peer queueing: when all peer slots are full, work runs
  local rather than queueing for a peer (deliberate: local latency
  beats peer queueing on a saturated small host; revisit with
  measured peer latency).
- Idle registry is in-process; persisting idle-job schedules across
  restarts belongs with the scheduler convergence (worker A).
- CPU-bound local work still shares the GIL; process-pool borrowing
  is the escape hatch, mesh peers the bigger one.
