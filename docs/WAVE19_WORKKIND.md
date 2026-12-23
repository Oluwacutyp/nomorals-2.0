# Wave 19 — Work-kind substrate: cpu / io / blocking declarations + routing

Owner: builder E. Files: `nomorals/core/lanes.py`,
`nomorals/core/farm_executor.py`, `nomorals/polyglot/**`,
`tests/test_wave19_workkind.py`, this doc. Base `cdfa8d44`.

## The audit (why this wave)

Routing by physics existed since wave 17, but almost nothing
declared its physics, and several routes were wrong.
`audit_work_kind_declarations()` (line-scan, labelled approximate)
on the base tree, re-run after this wave:

| measure | value |
|---|---|
| files scanned | 3,829 |
| total declarations | 23 |
| substrate declarations (lanes/farm_executor/polyglot, incl. docstring examples) | 22 |
| call-site declarations in departments | 1 (a docstring in `workspace/remote_vcpu.py`) |
| `.submit(` sites | 600 |
| executor construction sites | 338 |
| unrelated `work_kind` literals (`tv`/`film` placements) | 2 |

Conclusion: the substrate was dead code in production. Departments
declare nothing, so everything ran `unknown` on lanes — CPU work
GIL-bound, blocking work able to wedge lane threads. This wave
fixes the substrate's correctness and makes declaring one line;
department call-site declarations are the integrator follow-up
(see Gates).

## Root bugs fixed (reproduced on base, pinned in tests)

1. **Explicit `io` routed to a sacrificial process.**
   `classify_work` set `routes=True` for io and the farm's direct
   path treated "not cpu" as blocking. IO now routes `io-lane`.
2. **Keyed blocking/cpu ran on the lane thread.** Per-key FIFO was
   preserved by sacrificing the physics. Keyed work now delegates
   off-lane while holding its key; a wedged native call times out
   in its sacrificial process.
3. **Unpicklable blocking ran on a lane thread** via the farm,
   bypassing `run_blocking_native`'s refusal. Now refused
   everywhere (`refused-unpicklable`), never executed.
4. **Cooperative work was mislabelled `io`.** Default is now
   honest `unknown` (observed); `work_kind=` labels it; declaring
   `blocking` cooperative work is refused (one `next()` slice can
   wedge a lane unkillably).
5. **Unrelated `work_kind="tv"` attribute crashed classification**
   (`ValueError` on submit). Plain `work_kind` attributes are
   honoured only when they name a known kind;
   `__nm_work_kind__` remains authoritative.
6. **Partials/bound methods lost declarations.** Classification
   unwraps partial/method/wraps chains.
7. **Unpicklable CPU ran inline on the submitting thread**
   (could block the owner lane on a closure). Now async on
   dedicated local CPU threads, labelled `local-unpicklable`.
8. **Owner CPU queued behind background CPU** in one process-pool
   FIFO. Background pool width excludes the owner reserve; owner
   CPU gets a dedicated worker (`process-pool-owner`).
9. **Sacrificial processes spawned unbounded.** Background
   concurrency is capped (`NM_BLOCKING_MAX_PROCESSES`, default
   `2 × cpu_pool_workers`, floor 2) with one owner-reserve slot
   background can never take; queue wait is measured separately
   from execution timeout.
10. **Routed wall time counted as lane busy time** on virtual
    cores. Routed work now accounts `routed_wall_s` separately;
    `busy_s` stays lane-thread occupancy (synthetic, labelled).
11. **Pool declaration beat callable declaration** in the
    thread-pool adapter. Precedence everywhere is now:
    per-job explicit > callable declaration > pool declaration >
    heuristic label > unknown. Explicit `unknown` is a real
    override (force lane + observation).
12. **Initializer + cpu/blocking pool silently broke correctness**
    (initializer thread-locals don't exist in process workers).
    Now a loud `ValueError` at construction / per-job.

## Declaration API

```python
from nomorals.core.lanes import work_kind, declare_work_kind

@work_kind("cpu")
def score_batch(rows): ...            # native/mesh/process

@work_kind("blocking", timeout_s=10)  # alias of blocking_native
def mt5_terminal_call(...): ...       # sacrificial process

@work_kind("io")
def fetch_group_history(...): ...     # lanes

declare_work_kind(scan_text, "cpu", native=scan_text_native)
```

Also: pool-level `PriorityLaneExecutor(..., work_kind="io")` /
`FarmThreadPoolExecutor(..., work_kind="cpu")`, per-job
`submit(..., work_kind=...)` / `submit_kind(...)`,
`map(..., work_kind=...)`, cooperative/idle `work_kind=` label.
Typos raise at declaration/import time.

## Routing table (one entry point: `route_declared_work`)

| kind | route | where |
|---|---|---|
| io | `io-lane` | lane threads (GIL released on IO) |
| unknown / heuristic | `farm-lane` | lane, observed thread-CPU/wall |
| cpu + native impl | `native-inprocess` | ctypes kernel threads (polyglot hotpath) |
| cpu, non-owner, mesh registered | `mesh-borrowed` | BorrowFarm seam; decline/error → process pool |
| cpu | `process-pool` | background workers = effective CPUs − owner reserve |
| cpu, owner | `process-pool-owner` | dedicated owner worker; **never mesh-borrowed** |
| cpu unpicklable | `local-unpicklable` | local CPU threads, GIL-bound, labelled |
| blocking | `sacrificial-process` | capped + owner-reserve slot, timeout kill |
| blocking unpicklable | `refused-unpicklable` | refused, never a lane thread |

Mesh seam: `register_mesh_borrower(fn)` where
`fn(fn, args, kwargs, meta) -> Future | None` (None declines,
raise = broken peer, both fall back locally and are counted).
`NM_WORK_MESH=off` disables offering. The integrator wires
`workspace.remote_vcpu.BorrowFarm` into this seam; until then
`mesh_borrower_status()["registered"]` is honestly `False` and
CPU work uses the local process pool.

## Truthful metrics (no busywork)

- `work_routing_stats()`: kind × route × outcome matrix with wall
  totals/averages, CPU pool widths/spawned, sacrificial
  cap/running/peak/queue-wait/timeouts/refused, mesh
  offered/accepted/declined/errors/owner-never-borrowed.
  Counts come only from real routed submissions.
- Farm `utilization()`: `actual_route_counts` +
  `kind_route_counts` name where work really ran;
  `route_counts` keeps the legacy `local-key-ordered` ordering
  label for keyed jobs (documented in `route_counts_note`).
  Lane occupancy vs measured host CPU vs process cores remain
  separate numbers (wave 17).
- Adapters (`PriorityLaneExecutor.stats`,
  `FarmThreadPoolExecutor.stats`, both dashboard aggregations)
  expose `work_kind_counts`, `kind_route_counts`,
  `actual_route_counts`, and the global `work_routing`.
- Idle work is unchanged: labelled categories only, measured
  headroom gate, never generated to inflate utilization.

## Polyglot

- Contract envelope carries optional `work_kind`
  (`cpu|io|blocking_native|unknown`, aliases normalized);
  `ToolResult` reports declared kind + `subprocess-contract`
  route. Default helper physics is `blocking_native`
  (sacrificial child, timeout kill).
- `scan_text`/`scan_jsonl` declare `cpu` with a native impl, so
  `farm.submit(scan_text, data)` routes `native-inprocess`
  instead of pickling megabytes to a process pool. Python
  references declare `cpu`; `build_or_none` declares `blocking`;
  toolchain probes `io`, provisioning `blocking`; buildcache
  hashing `cpu`, cache IO `io`.
- Matrix rows carry `work_kind`; `recommend_for_work_kind(kind)`
  ranks languages by declared physics; doctor prints best-fit
  per kind.

## Benchmarks (this host: 4 effective CPUs, reserve 1, bg pool 3)

- Local serial burn: 0.296 s. Four background CPU burns drain in
  0.86–1.04 s on 3 background workers (owner reserve held back —
  the honest cost of the guarantee).
- Owner IO latency under background CPU saturation: median
  4.3 ms. Owner CPU job: 0.6–3.7 ms (dedicated worker, no FIFO
  behind background).
- Polyglot scan, 2 MB corpus: Python 3.67 MB/s vs C native
  463 MB/s, ~126×, exact parity.

## Tests

`tests/test_wave19_workkind.py` — 19 tests, all passing isolated
(`env -i NM_HOME=...`): declarations/aliases/partial/method,
attribute collision, native seam, io-never-sacrificial, keyed
blocking timeout, unpicklable refusal (farm + adapter),
unpicklable CPU async, declared-fn routing, cooperative honesty,
routed-wall accounting, owner reserve worker, mesh seam
(non-owner only, decline fallback), sacrificial cap, pool-level
declaration + precedence, initializer conflict, polyglot
contract/hotpath/matrix, audit counting.

## Gates / integrator follow-ups (outside this ownership)

1. **Department declarations**: ~600 submit sites, effectively
   zero declarations. Declare at department pool construction
   (`work_kind=`) or on hot callables (`@work_kind(...)`),
   starting with agents/tools/accounts (most submit sites).
   Heuristic labels in stats (`work_kind_counts` vs
   `kind_route_counts`) show where unknown work is actually
   cpu-like (`observed_work` ratio) — declare those first.
2. **Mesh wiring**: register `BorrowFarm` via
   `register_mesh_borrower` at startup; owner work is already
   excluded by the seam.
3. **Live proof**: MT5/browser blocking call sites declaring
   `blocking` with real timeouts on the RDP; multi-group IO
   latency with declared io pools.
4. Legacy `local-key-ordered` label in `route_counts` can be
   retired once dashboards read `actual_route_counts`
   (wave-17 test pins it today).
