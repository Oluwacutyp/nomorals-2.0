# Wave 20 A — Work-kind declarations: agents / tools / accounts

Owner: builder A. Files: `nomorals/agents/**`, `nomorals/tools/**`,
`nomorals/accounts/**`, `nomorals/core/lanes.py` (audit section
only), `tests/test_wave20_workkind.py`, this doc. Base `5e3771cd`.
Uncommitted; shared tree with other wave-20 builders.

## Before / after (audit line-scan, labelled approximate)

Before: **zero** declarations in all three departments (wave-19
audit: ~600 submit sites repo-wide, 1 call-site declaration total).
After, `audit_work_kind_declarations()` per department:

| dept | declarations | by kind | non-unknown | submit sites | executor sites | routed coverage* |
|---|---|---|---|---|---|---|
| agents | 0 → 34 | io 21, cpu 1, unknown 12 | 22 | 82 | 33 (+2 process) | 0.67 |
| tools | 0 → 25 | io 18, cpu 1, blocking_native 1, unknown 5 | 20 | 20 | 16 (+1 process) | 1.00 |
| accounts | 0 → 4 | io 3, unknown 1 | 3 | 22 | 4 | 0.75 |

\* `routed_declaration_coverage_of_executor_sites` =
min(1, non-unknown declarations / executor sites). Approximate
migration gauge: one pool declaration covers a whole pool, one
callable declaration many submits. Explicit `unknown` is a
deliberate observed door and is **not** counted as routed coverage.
Executor-site counts dropped vs the naive pre-wave count
(35/18/4) because the audit now excludes comment-only lines.

Repo-wide at audit time (includes other builders' in-flight work):
86 total declarations, 64 call-site, 603 submit sites, 335 executor
sites, 10 process-pool sites; `tv`/`film` still counted unrelated.

## Classification (by what submitted work actually does)

- **io pools** — work that waits: debate/delegation/swarm/research/
  deep-search/search-jobs/fan-out role agents (model + tool waits),
  command-lane brain pool, group-turn executor, provider probes
  (converted from stdlib to the farm adapter), network scan, OSINT
  probes, proxy harvest/test/rotation, speedtest downloads, deals,
  price history, smarthome, model provisioning downloads, accounts
  health + temp-mail/temp-sms provider probes.
- **cpu** — `tools/repo_index._parse_job` (`@work_kind("cpu")`,
  module-level picklable AST parse; its ProcessPoolExecutor already
  existed), HybridExecutor process pool labelled cpu-by-construction.
  No pool was declared cpu: every cpu-leaning pool here submits
  bound methods/closures (db-agent arranging, code indexer), where
  cpu routing would only shrink to local-unpicklable threads —
  honest unknown + observed stats instead of a fake route.
- **blocking_native** — only as a truth label on the rendered
  browser lane (`_BrowserLane.work_kind`): Playwright sync calls are
  blocking physics but affinity-bound to the session thread, so
  sacrificial routing would break correctness. No blocking pool:
  no homogeneous picklable native call site exists in these
  departments, and blocking closures are refused by design.
- **unknown pools** — generic/arbitrary doors: blackboard trigger
  callbacks, build-swarm worker_fn, db-agent arrange, fast
  deterministic commands, partner/accounts department doors,
  scheduler dispatch, subagents, supervisor, redteam, code
  executor/indexer, tool registry health + call_many, HybridExecutor
  thread pool (IO + CPU-fallback mix), runtime-vcpu fallback/factory
  doors. Unknown = lane + observed thread-CPU/wall, never a guess.

## Per-job doors (mixed/hot paths)

- `PartnerPipeline.submit(..., work_kind=)` and
  `AccountsPipeline.submit(..., work_kind=)`: io/unknown keep the
  metrics-wrapper path; cpu/blocking submit the caller's fn itself
  (the wrapper closure cannot cross a process boundary and is
  refused for blocking), metrics via done callback. Blocking
  closure → refused future, never a lane thread.
- `CommandLaneDispatcher.submit(..., work_kind=)` forwards;
  `GroupTurnRuntime.submit(..., work_kind=)` labels owner/slow
  turns (io/unknown only — the wrapper is a bound method);
  scheduler job rows may carry `work_kind` (io/unknown label;
  cpu/blocking jobs use detached/native paths, never a fake label
  on the dispatch closure).
- `fanout.map_reduce` / `fan_out_compare`, `workflow.parallel`,
  `trace_view._run_with_timeout` accept caller `work_kind=`
  (model spans declare io, tool spans unknown).
- HybridExecutor: `TaskKind.IO` tasks declare io per job via
  `submit_kind`; CPU fallbacks stay labelled unknown on the thread
  pool rather than fake-routed through an unpicklable trampoline.
- `RuntimeVCPUAdapter`: callable declarations now route without a
  per-call repeat; explicit io no longer borrows (only off-lane
  physics borrows — same root class as wave-19 bug 1, adjacent
  surface); `submit_named`/`map` forward `work_kind`; pool
  factories default honest unknown.
- Hot callables `@work_kind("io")`: `tcp_probe`, `_probe_site`,
  `_download_once`, `RotationPool._probe_one`,
  `ProxyTester.test_one`, `_vision_call`, search-jobs `_work`,
  `_research_angle`, `_search_one`, `_safe_call`, delegation
  `_execute`, swarm `_run_leg`, partner `_pump` /
  `_greet_discord_newcomer`.

## Observed audit (lanes.py audit section)

`audit_work_kind_declarations(root=None, observed_stats=None)`:

- Per-department `declarations_by_kind`, non-unknown vs unknown
  split, submit/executor/process-pool sites, routed coverage,
  declarations per executor/submit site. Comment-only lines
  excluded; `declare_work_kind(...)` calls counted.
- `observed_recommendations` from stats shape (farm
  `utilization()` / department stats / department→stats mapping):
  unknown cpu-like (ratio ≥ 0.8) → declare cpu on hot picklable
  callables; io cpu-like → misdeclared review; unknown io-like
  (≤ 0.2) → declare io; cpu mostly-waiting → review io. Minimum
  evidence (wall ≥ 0.05 s or ≥ 3 slices), sorted by wall, every
  recommendation labelled `approximate: True` with its basis. It
  never auto-declares: only the department knows picklability /
  affinity. With no stats and auditing the real package, it reads
  the live shared farm if one already exists (never spawns one);
  `observed_source` names where the numbers came from.

## Tests

`tests/test_wave20_workkind.py` (9 tests) + wave-19 suite, isolated
(`env -i PATH=$PATH HOME=$(mktemp -d) NM_HOME=same`): **28 passed**.
All 43 changed modules import clean isolated.

## Gates / follow-ups

1. Partner chat/owner pools stay stdlib: pumps are long-lived
   per-chat drain loops; farm migration changes occupancy/watchdog
   semantics and needs live multi-group proof (physics declared on
   the callables meanwhile). Tour-probe pool likewise deliberate.
2. Remaining departments (~470 submit sites outside
   agents/tools/accounts) still declare ~nothing; observed
   recommendations should order that migration.
3. Tool registry per-tool kinds (call_many/health are unknown
   pools) need tool metadata carrying physics at registration.
4. Media-edit job closures (ffmpeg) and scheduler cpu/blocking
   jobs need picklable entrypoints before they can declare
   cpu/blocking honestly.
5. Live proof owed: declared io pools under multi-group load;
   cpu door through partner/accounts on the real farm.
