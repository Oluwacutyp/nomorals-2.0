# vCPU Farm — virtual cores, borrowing, and useful idle work (wave 15 F)

Stephanie's directives: *use vCPU and farms to assist systems with even
smaller threads, more space and lanes* — and then, correctly:
*vCPU always idle, what's the use.*

> **Wave-17 correction (read first):** Stephanie meant *actual host
> vCPU use*. Software vcores/lanes are concurrency and fairness, not
> compute. Every "busy %" in the wave-15/16 sections below is farm
> **lane occupancy** (worker-thread wall-clock, including IO waits) —
> synthetic as a CPU number. The wave-16 "busy 99.3%" was lane
> occupancy in a synthetic window, **not** 99.3% host vCPU
> utilization, and must not be presented as real. Wave 17 (bottom of
> this doc) measures and names the three numbers separately:
> `lane_busy_fraction` vs `host_cpu_utilization` (/proc/stat delta)
> vs `process_cpu_cores`.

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
| **Lane occupancy after labelled idle indexing** (30 files) | **lane busy 81.3% / lane idle 18.7%** (thread occupancy, not host CPU), idle-work 0.0021 s = 99% of lane-busy, by-kind `idle:indexing` |
| Standard latency vs running speculative idle job, 1 thread | **1.13 ms**, preemptions counted, idle job still completes all 200 items |
| Borrow, 2 fake peers | 20/20 borrowed, each executed once |
| Peer death before start | local-fallback, executed exactly once |
| Idempotency key resubmit | deduped, executed once |
| Ambiguous failure, non-idempotent | error surfaced, **not** re-run |
| Process-pool peer / RemoteFarm mesh peer | borrowed, correct results |
| Capability 1 vs 8 threads | manifests identical except width; identical results |


## Wave 16: department pools ride the farm

The 132 private `PriorityLaneExecutor(` sites are migrated: the
executor is now a **shared-farm adapter by default**
(`nomorals/core/lanes.py`), so every existing department pool
executes on its department virtual core (`dept:<name>`, derived
from the pool's thread-name prefix or calling module — no
call-site edits) with **zero private threads**, while the adapter
enforces the pool's exact semantics before dispatch: `workers`
concurrency cap, interactive reserve (background never takes the
reserve slot), per-key FIFO (keys namespaced per pool instance,
so two departments' `chat-1` never serialise against each
other), aging (background caps below owner, idle caps at
background), and per-lane `max_pending` backpressure.

- **Owner never waits:** INTERACTIVE jobs dispatch to the farm's
  reserved owner lane and bypass a cap saturated by non-owner
  work. Owner work filling the cap still bounds owner
  concurrency (an owner batch keeps its width), and an
  explicitly serial pool (`workers=1, interactive_reserve=0`)
  keeps serial FIFO — those are department invariants, not
  artificial limits. A wave-15 owner-lane race was fixed along
  the way: owner jobs dispatched from completion callbacks while
  their key was still held farm-side now spawn overflow when the
  key frees instead of serialising on the reserved thread.
- **Opt-out / fallback, per department:** `farm=False`
  constructor arg, `NM_DEPT_FARM=off` kill switch,
  `NM_DEPT_FARM_ONLY=a,b` opt-in list, `NM_DEPT_FARM_EXCLUDE=a,b`
  exemptions. If the farm cannot be built or dies under a live
  pool, the pool converts to private threads, requeues
  undispatched work, and reports `backend="private-fallback"`
  with the reason — work is never lost, farm semantics never
  faked. `shutdown()` drains the pool, never the shared farm.
- **Elastic shared farm:** initial width near CPU width
  (`NM_FARM_THREADS` pin), growing on real demand — deep queue
  immediately, all-workers-busy-with-pending after a 10 ms
  recheck (the nested cross-department submit shape that
  deadlocks a fixed shared pool) — up to `NM_FARM_MAX_THREADS`
  (default `min(256, max(64, cpu*32))`), shrinking back after
  30 s parked. Migrating departments never designs concurrency
  down; stride weight per department core is its summed pool
  cap, preserving relative throughput under saturation.
  Utilization capacity is a time integral, so growth/shrink
  never flatters busy %.
- **Labelled idle only:** `pool.submit(priority=IDLE)` without a
  category is refused; `pool.submit_idle(work, category=...)`
  runs cooperative preemptible idle work that never consumes a
  pool slot. `RuntimeVCPUAdapter` now shares the same farm by
  default (explicit `physical_threads` = private tiny-host farm),
  offers `department_pool(name)` as the on-ramp, and
  `register_default_idle_jobs(root, modules)` for opt-in
  indexing/cache-warming.
- **Dashboard:** `nm workspace vcpu|util|idle` (and `status`)
  now finds the shared farm even with no adapter attached and
  reports department pools on farm vs private vs fallback,
  private threads avoided, net threads saved, per-department
  caps/queues, and a why-idle line that reflects migration.

Proof (`tests/test_wave16_department_farm.py`, isolated env,
plus `test_core_lanes`, `test_wave15_vcpu_farm`,
`test_command_lanes`, `test_group_runtime_lanes`,
`test_remaining_tier0`, `test_wave14_cmdline_lanes`,
`test_api_surface` green):

| Scenario | Result |
|---|---|
| Static audit | 133 sites (132 base + 1 adapter on-ramp), 129 production excl. lanes self-proof + bench proofs, **0 explicit opt-outs — all migrate by default** |
| Owner latency, pool cap + 1-thread farm saturated | **0.37 ms** |
| Owner 2 keys × 4×0.15 s (per-key serial floor 0.60 s) | 0.603 s (cross-key parallel) |
| 20 departments × 5 jobs, 2 physical threads | 0.28 s, every department completed 5/5 |
| Elastic nested cross-department submit, 2 threads | no deadlock, grew 2 → 4; deep queue 4 → 8; shrank 8 → 2 after idle |
| Utilization before dept pools + idle work | busy 0.0% / idle 100.0% |
| Utilization after (8 dept pools + labelled indexing) | **lane occupancy 99.3% / lane idle 0.7%** (synthetic thread occupancy incl. IO waits — *not* host vCPU utilization; see wave-17 correction), by-kind `dept:*` + `idle:indexing` |
| Dashboard, 21 pools active | 21/21 on farm, 164 private threads avoided, **net 155 threads saved** |

## Remaining, honestly

- ~190 raw `ThreadPoolExecutor(` constructions still bypass the
  farm (wave-16 scope was the 132 lane pools); migrating those is
  the next on-ramp, same adapter shape.
- No production caller starts the idle-work ticker yet:
  `register_default_idle_jobs` is explicit opt-in, department
  real work now feeds the farm, but periodic labelled idle
  filling awaits a runtime wiring decision.
- Borrowed peer queueing: when all peer slots are full, work runs
  local rather than queueing for a peer (deliberate: local latency
  beats peer queueing on a saturated small host; revisit with
  measured peer latency).
- Idle registry is in-process; persisting idle-job schedules across
  restarts belongs with the scheduler convergence (worker A).
- CPU-bound local work still shares the GIL; process-pool borrowing
  is the escape hatch, mesh peers the bigger one.

## Wave 17 F: actual host vCPU truth

### Audit verdict

Stephanie was right and the metric was wrong. `VirtualCPUFarm.
utilization()` computed `busy_pct` as worker-thread wall-clock
occupancy over capacity thread-seconds. A thread asleep on IO, a
socket, or `time.sleep` counted fully "busy" while burning no CPU.
Proof, measured this wave: two lane threads sleeping 0.4 s report
**lane occupancy 99.5%** while the process burns **0.007 cores**.
The wave-15 "81.3%" and wave-16 "99.3%" are that synthetic number.
Nothing measured actual host CPU, steal, cgroup quota, or affinity;
CPU-bound work submitted to lanes serialised on the GIL with no
routing; idle work filled slices with no host-pressure ceiling, so
"fill the vCPUs" could have meant competing with the owner.

### The three numbers, never conflated (`core/lanes.py`)

`utilization()` now reports, over the window since start/last mark:

- `lane_busy_fraction` / `lane_busy_pct` — thread occupancy,
  `lane_busy_is_synthetic: true`, with `lane_busy_meaning` spelling
  out "NOT host CPU utilization". `busy_pct`/`idle_pct` remain as
  deprecated aliases, labelled in `deprecated_aliases`.
- `host_cpu_utilization` — measured `/proc/stat` aggregate delta
  (busy = total − idle − iowait), plus `host_steal_fraction`,
  `host_iowait_fraction`, per-CPU utilization, loadavg, PSI
  `cpu.pressure`. `None` + reason when unmeasurable or the window
  is too short — never fabricated, never copied from lane numbers.
- `process_cpu_cores` — this process's real burn
  (`process_time` delta / wall), `children_cpu_cores` (reaped
  children only on Linux; a live process pool's burn shows in host
  utilization first), `process_cpu_fraction_of_effective`.
- `status_text`: one truthful line, e.g. `host CPU 13.8% of 4
  effective vCPU(s) | process 0.007 core(s) | lane occupancy 99.5%
  (synthetic thread occupancy incl. IO waits, not CPU) | …`.
- `observed_work`: per work-kind wall vs thread-CPU ratio
  (io-like ≤0.2, cpu-like ≥0.8) — unknown/misrouted work teaches
  the stats from measured physics instead of name guesses.

### Real capacity (`host_cpu_capacity()`)

`effective_cpus` = binding constraint among sched affinity, cgroup
v2 `cpu.max` quota, cgroup v1 CFS quota, cpuset width, logical
count — each input reported with provenance. This host: 4 logical,
affinity 4 `[0,1,2,3]`, `/proc/stat` 4 CPUs, cgroup root unlimited
(no `cpu.max`), effective **4.0**, binding = sched affinity.
`owner_reserve_cpus` = quarter of effective, clamped [0.25, 1.0]
(1.0 here) — real capacity held back from idle admission and
CPU-pool sizing; owner work itself is never capped.
`cpu_pool_workers` = floor(effective − reserve) = 3 here. Shared
farm lane width and `RemoteFarm` local width now size from
effective CPUs, not raw `cpu_count`.

### Work classification + routing by physics

`classify_work(fn, explicit=, label=)`: explicit `work_kind` >
fn's `__nm_work_kind__` > conservative name-token heuristics
(label/recommend only) > honest `unknown`. Only declared kinds
route — a name guess never moves a callable across a process
boundary. Routes, wired through `VirtualCPUFarm`,
`PriorityLaneExecutor`, `FarmThreadPoolExecutor` (pool-level
`work_kind=` + `submit_kind()`), `BorrowFarm`, `RemoteFarm`, and
`RuntimeVCPUAdapter` (`submit`/`submit_virtual`):

- **io** → farm lanes (threads release the GIL; lanes scale).
- **cpu** → process pool (real cores) / mesh borrowing
  (`BorrowFarm` borrows by physics, not queue depth; no peer →
  local process pool). Subinterpreter availability is probed and
  reported in the capability manifest (absent on Python 3.12 —
  not claimed). Unpicklable closures run local, route labelled
  `local-unpicklable`; keyed work keeps per-key FIFO, route
  `local-key-ordered` (adapter `_execute` still delegates it).
  Farm-level routing holds no lane thread waiting.
- **blocking_native** → sacrificial process with `timeout_s`
  kill (MT5/ctypes/GPU-sync wedges become TimeoutError, lane and
  owner unaffected). Unpicklable blocking work is refused rather
  than run where a wedge is unkillable.
- **unknown** → lanes, observed; declare `work_kind` to route.

### Idle work: useful, preemptible, headroom-capped

Idle admission (`idle_headroom`) requires measured host
utilization under the ceiling (default **70%**, `NM_IDLE_HOST_
CEILING`, hard-capped 95% — never target 100%), steal <5%,
load/effective-CPU <1, PSI some-avg10 <20%, and idle concurrency
within `ceiling×effective − owner_reserve` cores. Unmeasured host
admits width 1, labelled unmeasured. Pressure stops *starting*
idle work and collapses idle concurrency to trickle width 1;
started cooperative jobs keep slicing (preemptible, quantum
bounded — many idle slices are IO waits burning no CPU), and a
never-started job deferred past `idle_max_defer_s` (default 2 s)
starts anyway, counted (`idle_deferred_jobs`,
`idle_defer_expired`) — delayed by pressure, never starved.
`IdleWorkRegistry` ticker checks headroom before starting due
jobs (`pressure_skips`, bounded 5 s, farm gate is authority).

### Benchmark (measured 2026-12-23, this VM)

Host: AMD EPYC 9D25, 4 vCPU (affinity 0–3), 8 GB RAM, Python
3.12.3, Linux 7.0. Shared host under parallel-builder load
(loadavg ≈1.8–3.4 during runs; process scaling is therefore a
floor, not a clean-room number). Widths via `taskset` affinity
(1/2/4 real; 8 = pool width 8 oversubscribed on 4 CPUs, labelled
simulated width). CPU job: pure-Python burn, 8 jobs; IO job:
`time.sleep(0.2)`, 16 jobs.

| Width (affinity) | Thread CPU (GIL) | Process-pool CPU | Thread IO |
|---|---|---|---|
| 1 (cpu0) | 1.158 s | 1.174 s | 3.208 s |
| 2 (cpu0–1) | 1.184 s | 0.850 s | 1.602 s |
| 4 (cpu0–3) | 1.168 s (rerun 1.179 s) | 0.779 s (rerun 1.016 s under load) | 0.801 s |
| 8 (oversubscribed, simulated) | 1.159 s | 0.940 s | 0.402 s |

- **GIL proof:** thread CPU time is flat (~1.16–1.18 s) at every
  width — lanes add concurrency, zero compute. Process pool
  scales (1.17 → 0.85 → 0.78 s best sample) until the real
  4-vCPU ceiling; width 8 oversubscription regresses, as physics
  requires. IO scales linearly on threads (3.21 → 0.40 s).
- **Lane ≠ host:** 2 sleeping lane jobs: lane occupancy 99.5%,
  process 0.007 cores, host CPU 13.8% (mostly neighbours).
- **Owner latency under CPU saturation** (4 burn jobs, 2-thread
  farm): routed to process pool **0.16–4.81 ms**; same burn as
  unknown work on lanes (GIL) **15.5–89.7 ms**. Routing is the
  owner reserve made real.

Proof: `tests/test_wave17_vcpu_truth.py` (13 tests: classification,
capacity/cgroup parsing, /proc/stat delta math + honest None,
lane≠host, cpu/blocking routing + timeout kill, adapter/borrow
routes, owner latency, idle headroom policy + pressure deferral/
trickle, manifest) plus wave-15/16/17 farm suites green in
isolated env.

### Remaining gates, honestly

- Dashboard text outside this builder's files still prints the
  deprecated aliases as "busy %": `nomorals/cmdline/commands/
  workspace.py` (`_utilization_line`) and the Workspace fleet
  metric (`nomorals/workspace/vcpu.py` `busy_fraction`,
  `workspace.py` `fleet_busy`) need the same rename to lane
  occupancy + host CPU line (`utilization()["status_text"]` is
  ready to consume). Not touched here — other builders' files.
- Heuristic classification labels only; departments declaring
  `work_kind` at submit sites is the adoption path for real CPU
  routing of existing burn-heavy jobs.
- `children_cpu_cores` undercounts live process-pool burn until
  workers are reaped (Linux accounting); host utilization is the
  truthful aggregate meanwhile.
