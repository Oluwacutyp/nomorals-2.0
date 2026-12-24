# Wave 44 — Speed: process / native / mesh / caching (builder B)

Base `1df486ef`. Scope: substrate disjoint from the lanes lane —
`nomorals/core/lanes.py` was audited but **not edited**; residuals
that live there are listed for its owner. Edited:
`nomorals/core/farm_executor.py`, `nomorals/native/__init__.py`,
plus `tests/test_wave44_speed_compute.py` and this doc. No census,
no README, no push.

## Audit summary

Routing physics (lanes, wave 19, verified in code): declared
`cpu` → native impl in-process → mesh borrower (non-owner only,
`NM_WORK_MESH=off` disables) → process pool (owner-dedicated
worker for interactive, background width = effective CPUs minus
owner reserve); unpicklable cpu → labelled local threads;
`blocking_native` → capped sacrificial process with owner-reserve
slot and timeout kill; `io`/`unknown` stay on lanes, heuristics
label only. That substrate is sound; the costs were around it:

1. **Farm-pool dispatch was O(n²)** (root-fixed, below).
2. **Native topk copied the whole matrix twice per query**,
   defeating the packed-array cache in `storage/vectors.py`
   (root-fixed, below).
3. **Dashboard stats probed the host per pool**: every
   `pool.stats()` embedded `work_routing_stats()`, and
   `farm_thread_pool_stats()` additionally called the uncached
   `host_cpu_capacity()` (reads `/proc/stat` + several cgroup
   files). Reporting cost grew with pool count (root-fixed:
   routing computed once at top level; host capacity TTL-cached
   with counted hits/misses, copy-isolated).
4. **Explicit work_kind classification rescanned per submit**
   (unwrap + token heuristics) even though an explicit kind's
   classification depends only on the kind string (root-fixed:
   bounded per-pool cache, hits/misses in `stats()`, failures
   never cached). Callable-declared classification is *not*
   cached — a declaration can change, and stale routing is worse
   than the scan.
5. Nested-overflow jobs dispatched into a saturated *private*
   pool could neither run (no elastic thread) nor be helped
   (helping only claims queued jobs) — nested `result()` waited
   for its timeout. Root-fixed: private backend holds overflow
   queued for the helping waiter / next completion; farm backend
   still dispatches immediately (elastic growth).

## Root fix 1: O(1) farm-pool dispatch

`FarmThreadPoolExecutor._dispatch` scanned the entire queue and
rebuilt it on every submit and every completion, calling
`Future.cancelled()` (a lock acquisition) per queued job per
scan. Profile, saturated `max_workers=1` pool, 1,000 queued
submits: **1,001,000 `cancelled()` calls, 5.4s profiled**.

Now: two seq-ordered deques (normal / nested-overflow).
Cap slot free → earliest live head (global FIFO, identical
ordering); saturated → overflow head only (nested work jumps the
cap, as before). Cancelled jobs are counted exactly once via a
done-callback and removed lazily at the head, so `pending` and
`cancelled` stay exact with no scan. `stats()` gains
`pending_physical` and `classification_cache`.

Benchmark (this host, saturated cap=1, submit-only wall):

| queued submits | before | after |
|---|---|---|
| 500 | 0.384s (768µs/submit) | 0.020s |
| 1,000 | 1.495s (1,495µs/submit) | 0.020s (20µs/submit) |
| 2,000 | 7.222s (3,611µs/submit) | 0.038s (19µs/submit) |
| 8,000 | (quadratic; >100s extrapolated, run killed) | 0.334s |

Per-submit cost is now flat in queue depth (~190× at 2,000).

## Root fix 2: native zero-copy packed buffers

`storage/vectors.py` caches `_native_flat` as `array('f')`
precisely to avoid repacking per query, but `native.topk(array)`
did `tobytes()` → `bytes` → `frombytes()`: two full matrix
copies per query. `dot(array, array)` copied both vectors;
`_to_f32(bytes-like)` pre-copied with `bytes(values)` before
`frombytes`. Now array('f') inputs are the kernel buffer
directly (read-only kernels), bytes-like inputs copy exactly
once, and `normalize` explicitly copies because its kernel
mutates in place (caller buffer verified untouched in tests).
`load()`'s configured-check is lock-free on the fast path.

Benchmark (7,000×512 float32, native kernel present, 20 queries):
`topk(array)` **0.73ms/query** vs simulated old round-trip
(`topk(matrix.tobytes())`) **5.36ms/query** — identical results.

## Caching added (all counted, none stale-routed)

- Explicit-kind classification: per-pool, ≤16 entries,
  `classification_cache {hits, misses, entries}` in pool stats.
  `map(work_kind="io")` over 20 items: 1 miss + 19 hits.
- Host capacity: TTL cache (`NM_HOST_CAPACITY_CACHE_TTL_S`,
  default 5s, 0 = always probe) for stats/dashboard paths only;
  `host_capacity_cache {hits, misses, cached}` in
  `farm_thread_pool_stats()`. Callers receive copies; mutating
  one cannot poison the cache (tested).

## Residuals for the lanes owner (not edited here)

- `lanes._picklable()` does a full `pickle.dumps((fn, args,
  kwargs))` on every declared-cpu/blocking submission, then the
  process pool pickles again — large args serialize twice. A
  cheaper check (pickle the callable alone + trust args, or
  catch the pool's own pickle failure) would halve that cost.
- `lanes._local_thread_pool()` calls uncached
  `host_cpu_capacity()` on *every* native/local submit, before
  checking whether the pool already exists — file IO per routed
  job. Move the width probe inside the creation branch (or reuse
  a TTL cache like the one added here).
- `lanes.host_cpu_capacity()` itself is uncached for all other
  callers (`runtime_vcpu`, `remote_vcpu`, farm sizing).

## Proof

- `tests/test_wave44_speed_compute.py` — 8 tests: non-quadratic
  saturated submit, exact-once cancellation accounting (queued
  cancel, shutdown `cancel_futures`), nested overflow on a
  saturated private pool, FIFO order, classification cache,
  host-capacity cache + copy isolation, native zero-copy parity
  incl. trailing-partial-row and normalize ownership.
  No pytest in this environment: run via a minimal
  approx/raises harness — 8/8 pass. Parent should re-run under
  the real suite.
- Existing `test_wave17_threadpool_farm.py` core tests (cap,
  serial, map/exceptions, shutdown/cancel, initializer, nested,
  fallback, farm-dies conversion, derivation) — 11/11 pass via
  the same harness with the farm fixture.
- `tests.test_native_fallback` via unittest — 19/19 pass.
- `python -m nomorals.core.farm_executor` self-proof OK.
