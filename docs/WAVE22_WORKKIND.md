# Wave 22 B — Work-kind declarations: remaining departments

Owner: builder B. Base `d3138726`, shared tree. Scope: executor/pool
construction call sites in every department **excluding**
`tech_radar/`, `capability_ladder/`, `community/`, `media/`,
`media_edit/`, `social/chat`, economy/games files (other builders),
plus this doc and `tests/test_wave22_workkind.py`. Uncommitted.

## Census (AST scan of executor constructions, in scope)

Before: 323 constructions, **249 with no `work_kind=`** across 188
files / ~106 departments declaring nothing (audit: 133 total
declarations repo-wide, 609 submit sites, 335 executor sites).

After: **231 sites declared** — 226 pool-construction literals plus
5 attribute truth-labels on leaf pools that cannot route
(`organs_bus` ×4, `tier0_rollback` ×1). By kind: **io 58, cpu 5,
unknown 168**. Audit repo-wide (shared tree, includes concurrent
builders): 365 declarations (io 122, cpu 14, blocking_native 10,
unknown 203, `__nm_work_kind__` 16), 610 submit sites, 336 executor
sites. Departments with zero declarations are now only the excluded
surfaces plus `anticipation` (cooperative idle specs, no executor)
and `llm` (a `db.submit`, not an executor).

**Remaining: 23 constructions with no `work_kind=` literal, all
named** (pinned exactly by the census test, no fake 100%):

- **Process pools, cpu by construction** (stdlib takes no
  `work_kind`): `agents/runtime` ×2, `core/lanes` shared cpu pool
  ×2, `godtier` ×2, `meta/dormant_inventory`, `tools/repo_index`,
  `workspace/remote_vcpu` runner (attribute-labelled cpu).
- **Affinity / abandonment private pools** (routing would break
  correctness): partner chat/owner pumps ×2 (wave-20 note: migration
  needs its own live proof), tour probe, scheduler legacy-abandoned
  handler, browser launch/owner lanes (Playwright affinity, already
  truth-labelled at the `run_browser_work` door), storage asyncdb
  (SQLite thread-local connection), runtime-vcpu stdlib fallback,
  farm-executor private backend itself.
- **Passthrough factories**: `runtime_vcpu.thread_pool` /
  `department_pool` (`kwargs.setdefault("work_kind", "unknown")` —
  caller declaration wins).
- **Attribute-labelled**: `remote_vcpu` local (unknown) and
  per-worker dispatch (io), `tier0_rollback` rollback pool
  (unknown; layer-0 leaf, farm import would break layering).

## Classification (by what submitted work actually does)

- **io (58)** — work that waits: source-health/anime/connectors/
  security probes and fetches, commerce cart/dunning/price checks,
  marketing AEO/guardrail/send, travel/flight/price watchers,
  finance feed + FX endpoint fetches, market quotes, relay
  fetch/sync, recruitment scrape, learning research/fetch, sync
  peers, offline sync drain, dashboard fetchers, federated search
  sources, codews git snapshot, system-profile disk/iface reads,
  native compile (compiler subprocess burns CPU in its own process;
  the thread waits — same physics as ffmpeg) and native lib loads,
  documents OCR (tesseract subprocess wait), and the sleep/gate-wait
  owner-lane proof pools.
- **cpu (5)** — only module-level picklable pure compute, so it
  really routes to the process pool (GIL: threads would be fake):
  audio/craft/music `_dept_workload` speed-proof pools (proof now
  measures the real off-lane route), wiki index tokenise shards
  (`WikiIndex._tokenise_shard` staticmethod, pages picklable),
  meta dormant symbol extraction (`_top_level_symbols`).
- **unknown (168)** — honest observed doors: generic department
  pipelines / `parallel_map(fn)` / dispatch batches / command and
  tool dispatch (api, mcp, console, cmdline fast+brain, scheduler
  firings, planning verdicts, organs dispatch), and cpu-leaning
  work that is closure/bound-method bound and cannot cross a
  process boundary (hardware point-cloud/grid/localize, wiki
  link/import/qa, recruitment tier scoring, research screening,
  property cross-listing, immune scan, vision stages, voice synth,
  lyric render, storage verify hashing, compat diff/report,
  builders/man-corpus parsing). Declaring these cpu would refuse
  the closures; declaring io would lie. A callable that declares
  its own kind still beats the unknown pool (proven in tests), and
  observed thread-CPU/wall ratios now accumulate per department to
  order picklable-entrypoint refactors.
- **blocking_native: none new.** No remaining pool submits
  picklable native work; the native-leaning pools (vision, voice)
  submit closures with progress/timeout affinity, so unknown +
  observed is the truth, not a sacrificial-process fake route.
- **Stdlib → farm migrations (3)**: `agency/sourcehealth` (io),
  `pulses` parallel_map (unknown), `security/social_enum` (io) now
  construct `FarmThreadPoolExecutor` with the declaration.
  `tier0_rollback` stayed stdlib (layer-0 leaf) with a label.

Misclassification check: existing cpu/blocking declarations in
scope are callable-level (`tools/repo_index` cpu entrypoint etc.);
no pool in scope declared cpu/blocking while submitting closures.
The one shape corrected is speed-proof pools measuring GIL-bound
threads as "parallel speedup" — now process-routed cpu.

## Tests

`tests/test_wave22_workkind.py` (8 tests), isolated env
(`env -i HOME=… NM_HOME=… PYTHONDONTWRITEBYTECODE=1`, sandbox
venv): **8 passed** — exact named-remainder census, audit
zero-declaration departments ⊆ excluded+anticipation/llm, declared
cpu callable beating an unknown department pool with
`cpu:process-pool` route counts, audio/craft/music cpu speed
proofs ok, wiki index shards > 1 (cpu route ran, not inline
fallback), migrated pools run, owner-lane proof holds, organs-bus
leaf label present.

Regression waves 19–21 workkind: **37 passed, 1 failed** — the
failure is `test_media_job_manager_kinds` in `media_edit/jobs.py`
(`NameError: idempotency_key`), another builder's in-flight
excluded surface, not this wave's files. 18 spot-imported edited
modules import clean isolated; all edited files parse.

## Gates / follow-ups

1. Cpu-leaning unknown pools need picklable entrypoints before a
   cpu label is honest (hardware grid/point-cloud, wiki
   links/import, recruitment tier, vision stages, storage verify).
   Observed ratios should order that work.
2. Partner chat/owner pump migration to farm still needs its own
   live proof (occupancy/watchdog semantics), per wave-20 note.
3. Per-job `work_kind=` doors on the ~100 generic
   `parallel_map`/pipeline submit APIs (wave-21 shape) remain the
   next surface; pool-level unknown + callable declarations cover
   routing today.
4. Live proof owed: io pools under multi-group load; wiki/meta cpu
   pools under owner-interactive pressure on the real farm.
