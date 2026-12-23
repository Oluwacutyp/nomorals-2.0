# Wave 22 builder C — tech-radar producer + daily ladder wiring

Base: main `d3138726`. Code-side only: no network, no credentials, no
real provider calls anywhere in this wave. Live fetchers plug into the
producer interface later; nothing here opens a socket.

## Problem

Wave 17 built the radar organ around *injected* fetchers and wave 21
built the daily ladder job *spec* — but no producer ever fed the radar
and no registrar ever put the daily run on the canonical scheduler.
A radar with no signals and a schedule that was never installed are
decoration, not autonomy. Technology advances daily (small platform
changes included); Devon has to see it move without a human wiring a
feed first, and the velocity ledger has to move daily or "static" is
never named.

## Tech-radar producers (`nomorals/tech_radar/producers.py`)

Producer interface: anything with `name`, `provenance`, and
`produce(ctx) -> Iterable[Signal]`. `ProducerContext` carries repo
root, clock, radar, known capabilities, and a per-producer signal
budget (idle-lane protection; `budget=None` or `owner_override=True`
is unlimited — the owner is never capped).

Four code-side producers, all `provenance=local_code_side`, every
signal carrying `source=producer:<name>` plus `raw` provenance tuples
and real evidence:

1. **StaleAssumptionProducer** — audits the codebase for designs built
   on old limits: hardcoded `MAX_*`/`*_LIMIT`/`*_CAP` constants,
   "cannot / not supported / workaround" claims in comments, magic
   platform limits (4096 etc. near platform words). Aggregated per
   (category, package), tiny clusters folded into a long-tail signal,
   each with real count + sample `file:line` evidence. Existence proof
   beats an assumed API limit; this finds the assumptions to
   re-verify.
2. **DependencyDriftProducer** — `pyproject.toml` bounds vs installed
   reality (`importlib.metadata`, local only). Out-of-bound installs
   are breaking signals; unbounded-above declarations and
   declared-but-absent extras (self-provisioning candidates) are
   aggregated signals.
3. **PlatformMatrixProducer** — capability × surface parity gaps.
   Injected matrix (`{capability: {surface: bool}}`, the parity
   tooling is authority when wired) or a labelled code-derived
   heuristic from surface-module contents. Heuristic gaps say so in
   the signal and carry lower trust.
4. **DepartmentBenchmarkProducer** — department wants with no covering
   capability (be-first signals: benchmark the best, invent the route
   if no precedent exists) plus injected benchmark gaps (ours vs best
   existing — surpass, don't match).

`LiveFetcherProducer(name, fetch)` adapts a live fetcher (changelog,
MTProto layer tracker, provider page) into the same interface,
`provenance=live_fetcher`. It is **never auto-registered**; the
integrator wires it when a real feed exists.

`run_producers(radar, producers, ctx=, gate_hook=)` dedupes via the
radar ledger, evaluates, audits assumptions, reports
emitted/new/duplicates/errors per producer (failures surfaced, other
producers continue), and calls the eval-gate hook per new signal
(hook verdict recorded in the ledger). `run_local_producers()` is the
one-shot cycle against the durable radar
(`<NM_HOME>/state/tech_radar/ledger.jsonl`) and atomically writes
`inputs.json` — stale/contradicted assumption count + adoption lags —
exactly where `capability_ladder.schedule` already reads. Adoption
lags count only externally-dated (`published_at`) stable/GA signals;
local signals invent no 0.0 lag samples.

Idle farm: `producer_idle_schedule()` is a labelled
(`idle:learning:tech_radar:producers`), cooperative, preemptible daily
spec yielding between producers. `tech_radar_idle_schedule(
include_producers=True)` adds it; default off keeps bare schedule
construction hermetic for tests/dry runs.

### Real run on this tree (isolated env, sandbox venv)

```
stale_assumption_audit      emitted 95   files 3827, lines 1,836,353,
                                         clusters 180, findings 1,490
dependency_drift            emitted 19   declared 43, installed 8,
                                         out_of_bound 2, absent 35
platform_matrix_gaps        emitted 7    capabilities 8, gaps 7
                                         (code_derived_heuristic)
department_benchmark_gaps   emitted 7    uncovered_wants 19
total emitted/new 128, duplicates 0, errors []
ladder inputs: stale_assumptions=1, adoption_lags_days=[]
```

The 2 out-of-bound installs are sandbox-venv reality, correctly
flagged: matplotlib 3.6.3 vs `>=3.7`, pytest 9.2.0 vs `<9`. Counts
move as the shared tree moves; second run against the same ledger
dedupes to ~0 new. Stale scan is ~12s under shared-tree CPU
contention (bytes prefilter + substring gates; was 35s naive).

## Daily ladder wiring (`nomorals/capability_ladder/daily.py`)

- `ensure_daily_ladder_job(scheduler)` registers
  `capability ladder (daily)` at cron `17 3 * * *` on the **canonical**
  agent scheduler (`schedule_jobs`) via `ensure_job` upsert by name —
  owner edits/disable state survive reboots. Routine (silent success,
  failures surface), heavy, skip-on-overlap, 30-min wall. A
  non-canonical scheduler is refused honestly instead of registering
  a job on a store nothing fires.
- `register_daily_tick_tool(registry)` binds
  `__capability_ladder_tick__` (extension capability
  `sys.capability_ladder`, `dict_ok` result protocol, same shape as
  the backup tick). `ensure_daily_ladder(scheduler, registry)` does
  both for boot.
- `run_daily_tick()` is what fires: code-side producers first (fresh
  radar inputs, passed explicitly to the ladder), then `daily_run`
  (ladder + velocity-ledger append + velocity alert file), then
  **failure-learning on regression**: alert or a per-mission score
  drop vs the previous ledger entry appends
  `failure_learning.jsonl` with verdict, alert reasons, regressed
  missions, causal failure categories, and the required strategy
  change before any learning delta is claimed. `schedule.daily_run`
  now includes additive `mission_failures` detail for this.
- Owner sovereignty: a `DISABLED` marker in the state dir pauses the
  run; `owner_override=True` runs anyway (recorded).
  `unlimited=True` lifts the producer budget and runs every mission.
- Injectable `daily_runner`/`producer_runner` seams for tests;
  scripted runs are labelled `provenance: scripted`, real runs
  `local_slice`. Claim level stays `local_slice_only` until live
  proof passes — a daily schedule is readiness, not live proof.

### Runtime hook (tiny, noted)

`nomorals/agents/partner/runtime.py` already referenced the radar idle
schedule. Two additions only (+15/−1 lines): the registrar-census
block calls `ensure_daily_ladder(self._scheduler, self.context.tools)`
next to email-triage/red-team, and the idle ticker now passes
`include_producers=True`. No other runtime change.

### Standalone proof (isolated env)

Real producers over this repo + one real mission
(`research_build_test`) through `run_daily_tick`, tmp state:

```
producers emitted/new 128, errors []
baseline before 0.5897 -> after_heldout 1.0, passed 1/1
velocity insufficient_history (first run) -> exit 2 alert,
failure-learning record written, claim local_slice_only
```

First-run alert is correct behaviour: one snapshot cannot be called
evolution, and the alert is named, never silent.

## Tests

`tests/test_wave22_radar_ladder.py` (15 tests, local/scripted only):
producer findings/drift/matrix/benchmark exactness on a mini repo,
dedupe + gate hook + error surface, budget vs owner-unlimited, live
fetcher interface, ladder-input honesty, durable dedupe, idle labels,
canonical registrar + non-canonical refusal, tick tool binding,
failure-learning on scripted regression, DISABLED/owner-override,
and the one-mission end-to-end tick. Adjacent suites re-run green:
wave17 radar (13), wave19+20 ladder (35), wave21 ladder (11).

## Remaining gates

- **Live fetchers**: changelog / MTProto-layer / provider-page feeds
  plug into `LiveFetcherProducer`; none wired yet, by design (no
  network/creds in this wave). Until then adoption lags stay empty
  and platform gaps are heuristic-labelled.
- **Parity matrix authority**: `PlatformMatrixProducer` should consume
  the real surface-parity matrix (`social/chat/parity.py`) once its
  shape stabilises; injected-matrix seam is ready.
- **Benchmark table**: department benchmarks are injectable; no live
  benchmark source feeds them yet.
- **Stale-scan slicing**: the audit is one ~12s idle slice; splitting
  per package would make it finer-grained preemptible.
- **Live proof**: daily local slices never raise the claim ceiling;
  provider/deployment/surface live-proof gates remain owed, and the
  first real daily firings on the deployment host need confirming
  (job present in `schedule_jobs`, exit-2 alert reaches a human).
