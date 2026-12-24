# Wave 44 — Speed lanes (no Telegram Serverless)

Stephanie's direction: speed from architecture, in-process. No
Serverless, no designing down, no real traffic in proofs.
Profile-aware runtime: **capability identical on every profile;
only sizing adapts** (widths/reserves/aging), with fairness floors
(owner reserve ≥ 1, command lane ≥ 1, aging > 0) that pressure
never breaches.

Base: `1df486ef` (wave 43). Scope of this builder: core
lanes/farm, command lanes, group runtime, scheduler loop, plus
`tests/test_wave44_speed_lanes.py`. A sibling builder owns
`core/farm_executor.py` queue indexing in the same wave; this
builder did not edit that file (its dispatch scan was the same
O(n²) class and is fixed there).

## Audit — serial points found (measured, base)

Bench shape: 4,000 trivial jobs queued behind saturated workers,
submit time + drain time after release.

| Path | Base submit | Base drain |
| --- | ---: | ---: |
| PriorityLaneExecutor, private threads | 545 ms | 27,465 ms |
| PriorityLaneExecutor on farm | 1,581 ms | 36,188 ms |
| VirtualCPUFarm direct (elastic) | 4,105 ms | 12 ms |
| FarmThreadPoolExecutor on farm | 29,863 ms | 18,732 ms |

Root causes, in impact order:

1. **O(n²) queue scans everywhere.** Lane executor `_pick_locked`
   rescanned all pending (plus a `Future.cancelled()` lock per
   element) on every pick; submit bound-check, dispatch fast-path
   and stats each rescanned too. Farm `_pick_locked` sorted all
   pending per worker wake; `_runnable_pending_locked` rescanned
   per enqueue; owner-overflow checks were `any()` scans.
   Profile of 1,000-job drain: pick+purge ≈ 90% of 4.5 s.
2. **Thundering herd.** Every enqueue/completion `notify_all`:
   up to 256 elastic farm workers woke to serialise on one lock
   doing O(n log n) pick scans, per submit.
3. **Cancelled farm jobs leaked.** Pick skipped them, never
   removed them: pending/bounds pollution and farm shutdown
   worker-exit blocked on cancelled pending.
4. **Idle gate parked workers over real work.** If the winning
   candidate was gate-denied idle work, pick returned `None`
   even with real work queued behind it.
5. **Group runtime global-lock costs.** Dedupe eviction was list
   `pop(0)` (O(20k) under the lock per message once full);
   dedupe check and seen-record were separate critical sections
   (concurrent redelivery could run the handler twice — a
   correctness bug found by the speed audit); `stats()` held the
   lock through executor/inbox/provider stats; mailbox
   owner-command scan was O(mailbox) per turn.
6. **Per-command filesystem stat.** Command classification
   `stat()`ed `runtime.py` and took a lock on every submit.
7. **Scheduler period drift.** Loop slept a full `tick_seconds`
   after each tick, so period = tick duration + tick_seconds;
   heartbeat re-ran `CREATE TABLE IF NOT EXISTS` every tick.
8. **Unbounded wait history.** Farm `_waits` grew for process
   life; `stats()` sorted all of it per call.
9. **Work-kind classification rescans.** ~40 name-token substring
   scans + repeated callable unwrapping on every submit.

## Fixes

- **Lane executor indexed queue** (`core/lanes.py`):
  seq→job dict + per-priority counters (O(1) bound/stats/
  dispatch fast-path), per-key FIFO deques + per-priority
  unkeyed deques, candidate heads only in one lazy heap per
  gate class (owner/mid/background/idle — reserve and cap gates
  act on whole classes, so a blocked class never hides an
  eligible one). Heap key `priority + enqueued_at/aging_s`
  orders by effective priority at any instant; exact effective
  priority is recomputed for the ≤4 class tops. Pick is
  O(log candidates), submit O(1). Cancellation removes a queued
  job via done-callback (unblocks its key head immediately).
  `notify(1)` instead of herd wakes (one job/slot/key freed =
  one worker needed).
- **Farm indexed candidates**: candidate heads only (free
  key-queue heads + top unkeyed per (vcore, gate class)); pick
  scans candidates with unchanged rank (aging band, stride
  pass, effective, seq) and home-core locality/stealing.
  Separate owner condition (same lock) so owner enqueues wake
  exactly the reserved thread; unkeyed enqueues always wake one
  worker (runnable even when not candidate top — a missed-wake
  0.25 s stall here was caught by `test_core_lanes` timing).
  O(1) pending/runnable counters; cancelled jobs removed by
  callback; idle-gate denial falls back to best real candidate;
  bounded recent-wait windows (4096) for percentiles.
- **Group runtime**: one lock acquisition for dedupe +
  backpressure + seen-window + mailbox append (fixes the
  redelivery race); deque dedupe eviction with future-identity
  guard; owner-command pending count skips mailbox scans;
  `stats()` snapshots under lock, computes outside it.
- **Command lanes**: classification cache revalidated at most
  once/second; hot path is a lock-free dict get.
- **Scheduler**: fixed-period tick loop anchored to tick start
  (overrun → immediate next tick, no catch-up burst); heartbeat
  DDL once per process, re-armed on failure.
- **Classification**: heuristic verdict cached by
  (module, qualname, label); declarations always checked first;
  callable unwrapped once.

Semantics preserved: per-key FIFO, owner reserve/bypass (serial
pool invariant intact), aging caps (owner never jumped, idle
never jumps real work), backpressure bounds, stride fairness,
elastic growth/shrink, idle headroom gate, failure isolation.
One documented nuance: among fully-aged jobs at the aging cap,
heap order is virtual-arrival instead of seq order.

## Timings after (same bench)

| Path | Submit | Drain |
| --- | ---: | ---: |
| Lane private | 69 ms | 299 ms |
| Lane on farm | 105 ms | 1,100 ms |
| Farm direct | 450 ms | 4 ms |
| Thread-pool on farm | 85 ms | 765 ms |

Submit ≈ 8–15× faster; queued drain ≈ 33–92× faster. Remaining
per-job cost on the lane→farm path (~0.27 ms/trivial job) is the
multi-lock dispatch chain (pool cond, farm cond, route/cumulative
accounting, future callbacks) — the next serial point if trivial-
job throughput ever matters more than turn latency; real turns
are IO-bound and unaffected. Farm-direct submit still pays
elastic thread spawning under burst (by design: growth tracks
demand, parked threads cost no CPU).

## Profile invariants (verified + pinned)

`tests/test_wave44_speed_lanes.py` (15 tests) proves, beyond the
timing/starvation shapes above:

- `capability_dict()` identical across embedded/termux/mobile/
  vps/pc/workstation and under heavy live pressure; farm
  `capability_manifest()` identical at 1 vs 8 physical threads.
- Command-lane sizing widths monotonic embedded→workstation,
  big hardware scales up, reserve/aging floors hold everywhere.
- Smallest (embedded) sizing runs the full command surface:
  deterministic + owner commands answer while the brain lane is
  saturated. Same surface, narrower scheduling only.
- 40 groups (Telegram + WhatsApp shapes) run parallel with
  per-group FIFO; concurrent redelivery runs the handler once;
  aged background is not starved by a standard stream; owner
  jumps saturated background on lane, farm, group and command
  paths.
- Scheduler loop period no longer drifts by tick duration.

Existing suites run green: `test_core_lanes`,
`test_wave15_vcpu_farm`, `test_wave16_department_farm`,
`test_command_lanes`, `test_group_runtime_lanes`,
`test_profile_runtune_sizing`, `test_sched_stuck`,
`test_scheduler_abandoned`, plus standalone self-proofs for
lanes / command lanes / group runtime. Full suite not run
(owed, as before); no live traffic proof claimed.
