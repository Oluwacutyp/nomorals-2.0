# Wave 21 C — Work-kind declarations: next departments

Owner: builder C. Files: `nomorals/impossible/**`,
`nomorals/social/telegram_pairing.py` (social/chat untouched —
builder B), `nomorals/mesh/**`, `nomorals/media_edit/**`,
`nomorals/browser/{provision,downloads,parallel,sessions}.py`,
`nomorals/missions/{department,runner}.py`,
`nomorals/music_sources/**`, `nomorals/characters/**`,
`nomorals/workspace/{vcpu,workspace,remote_vcpu,inbox,rooms}.py`,
`tests/test_wave21_workkind.py`, this doc. Base `7e965cf3`.
Uncommitted; shared tree with other wave-21 builders (api/,
capability_ladder untouched).

## Before / after (audit line-scan, labelled approximate)

Before: **zero** real declarations in eight departments; workspace's
single `cpu` was a docstring literal in `remote_vcpu.submit_routed`,
not a declaration. After, `audit_work_kind_declarations()`:

| dept | declarations | by kind | submit sites | executor sites | routed coverage* |
|---|---|---|---|---|---|
| impossible | 0 → 8 | io 3, unknown 5 | 16 → 17 | 7 | 0.43 |
| social† | 0 → 1 | io 1 | 14 | 1 | 1.00 |
| mesh | 0 → 4 | io 1, unknown 3 | 13 | 4 | 0.25 |
| media_edit | 0 → 12 | blocking 5, cpu 2, io 4, unknown 1 | 11 → 12 | 2 | 1.00 |
| browser | 0 → 5 | blocking 2, io 3 | 10 | 5 | 1.00 |
| missions | 0 → 2 | unknown 2 | 10 → 11 | 2 | 0.00 |
| music_sources | 0 → 7 | io 6, unknown 1 | 10 → 11 | 7 | 0.86 |
| characters | 0 → 3 | io 1, unknown 2 | 9 → 10 | 3 | 0.33 |
| workspace | 1‡ → 6 | cpu 2, io 1, unknown 3 | 22 | 4 | 0.75 |

\* min(1, non-unknown declarations / executor sites); explicit
`unknown` is a deliberate observed door, not routed coverage.
† social counts include `social/chat/**` (builder B's surface,
untouched here); the one declaration is the non-chat pairing loop.
‡ docstring literal, still counted by the line-scan; the real new
declarations are the other five. Submit sites grew by 5 because the
new per-job doors add submit call sites of their own.

Repo-wide at audit time (includes other builders' in-flight work):
133 total declarations (86 at base), 111 call-site (64 at base),
609 submit sites, 335 executor sites.

## Classification (by what submitted work actually does)

- **io pools** — work that waits: prior-art + digest-source network
  sweeps (impossible), music download/enrich-hop/enrich-batch/
  health-probe/play/radio-check, mesh peer-health probes, browser
  downloads / parallel reads / session-tab probes, character store
  file loads, remote-farm per-worker dispatch threads.
- **unknown pools** — generic/arbitrary or closure-bound doors:
  impossible/music/missions/characters department pipelines,
  impossible stage fan-out (local deterministic closures + one io
  stage declared per job), submit-many, cross-query bridges,
  digest tick (injected fns), mesh shard apply + hub accept lanes
  (local store + replication mix, per-shard FIFO), mission step
  batch (arbitrary tool/model/local steps bound to mission state),
  character casting (pure scoring is cpu-leaning but the fn is a
  closure over roster/graph — cpu routing cannot cross, so honest
  unknown + observed), workspace inbox sweep + rooms tick,
  remote-farm local fallback, media parallel-proof.
- **cpu** — only picklable: `media_edit.department._dept_workload`
  (declared + its speed-proof pool, so the proof measures the real
  off-lane route), remote-farm process pool label. No other pool
  declared cpu: every other cpu-leaning pool submits closures.
- **blocking_native truth labels, affinity-bound** — browser launch
  + owner lanes (Playwright sync objects are born/used/closed on
  their lane thread; sacrificial routing would break correctness),
  studio closure renders on the dedicated media lanes (progress/
  cancel affinity). Labels inform; they never reroute.
- **io affinity label** — Telegram pairing flow: coroutines wait on
  the network but Telethon binds the client to the flow's one
  event-loop thread for life.

## Per-job doors (mixed/hot paths)

- `ImpossiblePipeline.submit/map_many(work_kind=)` and
  `MusicSourcesPipeline.submit/map_many(work_kind=)`: cpu/blocking
  submit `fn` itself (map_many passes the item as arg, no lambda
  wrapper); blocking closure → refused future.
- `MissionPipeline.submit/run_many` and
  `CharactersPipeline.submit/run_parallel` (`work_kind=` / item
  `work_kind`): io/unknown keep the metrics wrapper; cpu/blocking
  submit fn itself, outcome grading/metrics via done callback
  (mission verdict grading preserved on the callback path).
- `VirtualCPU.submit/submit_many(work_kind=)` and
  `Workspace.submit/map(work_kind=)`: cpu/blocking trampoline
  through `route_declared_work` — the core thread only waits,
  queue/priority/owner-reserve unchanged; declared callable kinds
  honoured undeclared; affinity derived from io/cpu when the
  caller left it balanced; bad batch kind queues nothing.
  `work_kind_counts` in core stats.
- `run_browser_work(work_kind="blocking_native")`: cpu refused
  (would fake-route affinity work); io/unknown labels accepted.
  `_Flow.submit(work_kind="io")`: cpu/blocking refused likewise.
- Media `JobManager.submit(work_kind=)` records physics on the job
  (`as_dict`, `metrics()["work_kind_counts"]`); closure renders
  stay on the dedicated lanes whatever the label — truth, not a
  fake route. New `submit_entrypoint(kind, label, entrypoint,
  args, kwargs, work_kind=)`: picklable entrypoints really route
  cpu/blocking off-lane (coarse progress, cancel before/after,
  blocking closure refused as a failed job). New
  `submit_ffmpeg(label, args, output=...)` via module-level
  picklable `_ffmpeg_entry`; `run_ffmpeg` declared io — the thread
  waits on pipes while the ffmpeg child burns CPU in its own
  process, so io-wait is the honest physics, not blocking.
  `submit_gen` declares io (backend service waits); studio renders
  declare blocking_native.

## Tests

`tests/test_wave21_workkind.py` (10 tests), isolated
(`env -i PATH=$PATH HOME=tmp NM_HOME=tmp`, fresh venv + pytest +
pillow): **10 passed**. Wave-19 + wave-20 workkind regression:
**28 passed**. All 34 changed modules import clean isolated.

## Gates / follow-ups

1. Remaining undeclared departments: **106 departments, ~343 submit
   sites, ~235 executor sites** declare nothing (largest: api 11 —
   builder E's surface — organs_bus 9, craftlibs/marketing 8,
   codews/community/computer/documents/music/partner/property 7).
   Observed-ratio recommendations should order that migration.
2. Missions routed coverage is honestly 0: steps are arbitrary;
   per-step physics needs step metadata carrying work_kind at
   definition time (runner pool is unknown until then).
3. Character casting could declare cpu only with a picklable
   scoring entrypoint (roster snapshot as plain data); mesh shard
   apply likewise needs a picklable apply entrypoint before any
   non-unknown label is honest.
4. Social/chat declarations are builder B's; social's audit row
   will move when that lands. Browser service/dom-driver submit
   surfaces (form submit, tab marshal) are affinity paths with no
   executor construction — labelled via the launch lanes only.
5. Live proof owed: declared io pools under multi-group load;
   media cpu entrypoint + vcpu cpu door on the real farm under
   owner-interactive pressure.
