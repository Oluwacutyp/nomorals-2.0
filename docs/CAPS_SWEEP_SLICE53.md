# CAPS sweep — slice 53: slice-52 leftovers (write-agents re-target + v96 re-pin)

Branch: `feat/games-classes-improve-slice53`, base `1f91a3d` (slice 52
head). Worktree: `~/workspace/nomorals-2.0-gc-s53`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s53/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_writer_actor.py`: 5 failures, re-target at the write-agents pool | Fixed (test-side re-target, option (a) for all 5) — no production surface was missing; each test now proves the same behaviour against the pool |
| 2 | `test_gapfix_db_stall.py::TestMigrationV89::test_v89_applies_and_indexes_news_delivery` — stale snapshot (`96 != 95`) | Fixed (test-side re-pin to 96) — v96 is legitimate; v89's index verified live |

No production code changed anywhere in this slice: the pool surface
already existed in full, and v96 is a real migration. Both fixes are
test-side, in the exact sense the task allows (stale value / superseded
design).

## 0. Baselines (pristine base 1f91a3d, before any edit)

Runner (all runs): `TMPDIR=~/workspace/cap-sweep-scratch/s53/tmp
~/.venv-s10/bin/python -m pytest <files> -q -p no:cacheprovider`.

| File | Total | Passed | Failed |
|---|---|---|---|
| `test_writer_actor.py` | 20 | 15 | 5 |
| `test_gapfix_db_stall.py` | 14 | 13 | 1 |

Baseline failures (all reproduced first, before any edit):

- `test_writer_actor.py` (dot string `.......F...FFFF.....`):
  `BoundedAcquireTests::test_lock_state_names_owner_thread_and_writer`
  (`writer_thread == "nm-db-agent-0"`, expected `"nm-db-writer"`);
  `WriterDeathTests` ×4 — `test_dead_writer_restarts_inline_on_the_write_path`,
  `test_inline_restart_guard_goes_loud_on_rapid_deaths`,
  `test_queued_waiter_gets_the_death_error`,
  `test_restart_mid_transaction_is_loud_not_silent` — all
  `AttributeError: 'Database' object has no attribute '_ensure_writer'`
  (×3) / `... has no attribute 'restart_writer_actor'` (×1).
- `test_gapfix_db_stall.py::TestMigrationV89::test_v89_applies_and_indexes_news_delivery`
  (`AssertionError: 96 != 95` at `test_gapfix_db_stall.py:120`).

Count correction vs slice 52's doc: slice 52 reported this file as
23 tests (17 passed / 6 failed on its base). The file holds 20 test
methods at `edd1e6f` and at `1f91a3d` alike (verified by grep on both
revisions and by the 20-dot baseline string) — the "23" was a miscount
in that doc, probably the `test_write_agents.py` total copied over.
Nothing was added or removed here; the baseline is 15/5, not 17/6.

## 1. `test_writer_actor.py`: 5 failures, re-targeted at the pool

### The design facts (evidence, not assumption)

Production `Database` runs the write-agents pool since 2026-12-09
(`nomorals/storage/db.py:2490` `_WriteAgents`): sub-agent threads
named `nm-db-agent-N` (`db.py:2583`), each with its own connection,
claiming jobs from a shared space — no queue, no single writer
thread. The pool's real death/restart/lock-state surface, all already
in production and already proven by `test_write_agents.py`'s
`AgentsDeathTests` (which pass on the base):

- `db._ensure_write_agents()` — lazy start; a DEAD pool restarts
  inline on the write path, bounded by the inline-restart guard
  (`db.py:734-775`); past the guard it raises `StorageError`
  ("database write agents are dead … inline restart refused …
  call restart_write_agents()").
- `db.restart_write_agents()` — explicit operator recovery, False
  when the pool is alive, True after a restart (`db.py:822-833`).
- Pool death fails pending waiters loudly with "write agents died"
  (the `_fail_all` path in `_WriteAgents.stop` / `_agent_failed`).
- A restart mid-transaction invalidates the epoch: the owner's next
  routed call raises "transaction was lost"
  (`db.py:847-891` `_check_txn_generation`).
- `lock_state()` names the owner thread in `"thread"` and the
  claiming agent in `"writer_thread"` (`db.py:702-706`):
  `(work or {}).get("agent") or "nm-db-agent"` — i.e. a real
  `nm-db-agent-N` name while a transaction is open, falling back to
  the bare `"nm-db-agent"` when no work is in flight.
- The old actor API is deliberately gone, not just renamed:
  `tests/test_scheduler_abandoned.py:112` asserts
  `hasattr(db, "restart_writer_actor")` is False, and
  `nomorals/agents/scheduler.py:4700` reaches it only through a
  `getattr` fallback.

So for every one of the 5 tests the decision is **(a) re-target at
the pool** — no production surface is missing, and option (b)
(building a restart/death path) would duplicate a path that already
exists. Nothing was deleted and nothing was weakened: each test
keeps proving the behaviour it was written for, against the current
design.

### Per-test decisions

| Test (old name → new name) | Decision | Pool surface now exercised |
|---|---|---|
| `test_dead_writer_restarts_inline_on_the_write_path` → `test_dead_agents_restart_inline_on_the_write_path` | (a) re-target | `restart_write_agents()` False while alive; pool killed via the space-claim patch; next `insert` restarts inline; `writer_inline_restarts` stat == 1 |
| `test_inline_restart_guard_goes_loud_on_rapid_deaths` (name kept) | (a) re-target | 3 kill+insert cycles, 4th kill → `insert` raises `StorageError` containing "write agents are dead" + "inline restart refused"; operator `restart_write_agents()` recovers, row lands, count 4 |
| `test_queued_waiter_gets_the_death_error` → `test_space_waiter_gets_the_death_error` | (a) re-target | Waiter queued in the space behind a live holder; pool killed; waiter fails with "write agents died" (was "writer actor died" / "pending queue") |
| `test_restart_mid_transaction_is_loud_not_silent` (name kept) | (a) re-target | Pool killed + `restart_write_agents()` mid-transaction; owner's next `execute` raises "transaction was lost"; lost row never lands; fresh transaction works |
| `test_lock_state_names_owner_thread_and_writer` (name kept) | (a) re-target | `"thread"` still the owner (`"writer-state"`); `"writer_thread"` now asserted `startswith("nm-db-agent")` — the index varies with which agent claimed the transaction (`nm-db-agent-0` on the baseline run, `nm-db-agent-2` in slice 52's after-run), so an exact pin cannot hold |

### What changed in the file

- `WriterDeathTests` → `AgentsDeathTests`; `_kill_actor` (patched
  `actor._next_job` to raise) → `_kill_agents` (patches the space's
  `claim` so the first claim still returns the trigger job and the
  next idle claim raises inside `_agent_run` — the exact mechanism
  `test_write_agents.py`'s `AgentsDeathTests._kill_agents` uses).
- `InterruptActorTests` → `InterruptAgentsTests`,
  `test_interrupt_aborts_stuck_fetchall_through_actor` →
  `..._through_agents`, comment reworded to the pool wording; the
  test itself is behaviour-identical and passed before and after.
- The "actor serializes on one connection" comment on the
  eight-threads test corrected to the pool wording (the lock is the
  serializer now); its assertions (`retries == 0`, `errors == 0`)
  are unchanged.
- File docstring gains a slice-53 NOTE recording the supersession
  (actor 2026-11-12 → pool 2026-12-09) and the re-target, so the
  next reader does not re-litigate it.
- Duplication note: the four death tests now mirror
  `test_write_agents.py`'s `AgentsDeathTests` nearly verbatim. That
  is deliberate, not an oversight: this file must keep proving the
  behaviour itself (the task forbids just deleting the tests), and
  the canonical pool suite lives in `test_write_agents.py`. If a
  later slice wants to de-duplicate, the place to do it is by
  pointing this file at the shared helper — not by dropping
  coverage.

### Negative controls (probe `probe_pool_negctrl.py`, log `probe_pool_negctrl.log`)

- A: during a live transaction `lock_state()["writer_thread"]` is
  `'nm-db-agent-0'` — a real agent name, not the old `"nm-db-writer"`
  and not the `"nm-db-agent"` fallback. The old exact pin would
  fail; the `startswith` assertion is load-bearing.
- B: a waiter against a LIVE pool (no kill) completes with outcome
  `[]` — no "write agents died" anywhere. The death-error assertion
  in the re-targeted waiter test only passes because the pool was
  actually killed.
- C: `restart_write_agents()` is False on a live pool and True after
  a kill; the dead pool records `dead_error ==
  'simulated agents death'`; the restart recovers and the next write
  lands. (The "write agent died: simulated agents death" traceback
  in the probe log is the pool's own loud logging of the simulated
  death — the kill working, not a failure.)

Result: **20/20 pass, timing-sensitive subset (AgentsDeathTests +
lock-state + interrupt, 7 tests) pass ×3 in a row** (logs
`after_timing_1/2/3.log`).

## 2. `test_gapfix_db_stall.py::TestMigrationV89` — stale snapshot re-pin

Verified live before touching the test (probe `probe_v96.log`):

- `latest_version() == 96`; `MIGRATIONS` holds 96 entries, versions
  contiguous 1..96; v95 is `media_queue_chat_id`, v96 is
  `scheduler_engine_root`.
- v96 is legitimate, not a migration that should not exist: it was
  renumbered from 95 at the scheduler/main merge (main's
  `media_queue_chat_id` took 95 first) — see the comment on
  `Migration(96, ...)` in `migrations.py:3577` and the in-place
  renumber path `MigrationRunner._renumber_v95_scheduler`
  (`schema.py:955`). The dedicated `test_migration_v95_renumber.py`
  already pins `latest_version() == 96`.
- v96's content (`_apply_scheduler_engine_root`): additive, idempotent
  scheduler-engine columns/indexes — `schedule_jobs` gains
  `blackout_dates`, `routine` (with the -1 sentinel + legacy-name
  backfill), `firing_claim`, `alert_on`, `retry_floor`,
  `detached_retry`, `depends_freshness_s`, `enable_missed`,
  `blackout_oneshot`, `dst_gap`, `rrule_month_end` plus two indexes;
  `schedule_runs` gains `status`, `scheduled_for`,
  `idempotency_key` plus an index; `scheduled_tasks` gains
  `fail_count`, `claim_token`, `claimed_at`, `last_error`,
  `paused_at` plus an index.
- v89 itself is intact: after a full `migrate()` on a fresh db,
  `idx_news_items_delivery` is present on `news_items`,
  `delivery_state` exists, and a second `migrate()` applies nothing
  (`applied == []`).

Fix (test-side, same stale-snapshot shape slice 51 fixed for the
registry totals): the pin moves 95 → 96 with the accounting in the
comment (renumber, merge order, pointer to
`test_migration_v95_renumber.py`). The test's subject — v89 applies,
indexes delivery, migrate is idempotent — is unchanged.

Result: **14/14 pass** (was 13 passed, 1 failed).

## Test numbers

| Run | Before (pristine base) | After |
|---|---|---|
| `test_writer_actor.py` | 15 passed, 5 failed (20) | **20 passed, 0 failed** |
| `test_gapfix_db_stall.py` | 13 passed, 1 failed (14) | **14 passed, 0 failed** |
| Both files together | 28 passed, 6 failed (34) | **34 passed, 0 failed** |
| Timing-sensitive subset ×3 (`AgentsDeathTests` + lock-state + interrupt; 7 tests) | — | **pass ×3, pass ×3, pass ×3** |
| Neighbours `test_write_agents.py` + `test_storage.py` + `test_migration_v95_renumber.py` | — | **133 passed, 0 failed** |

Logs: `~/workspace/cap-sweep-scratch/s53/baseline_writer_actor.log`,
`baseline_gapfix.log`, `after_both.log`, `after_timing_1/2/3.log`,
`after_neighbours.log`, probes `probe_v96.log`,
`probe_pool_negctrl.py` (+ `.log`).

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s53/boot-home`):
**exit 0**. The line "Devon: ready" does **not** appear anywhere in
the output (doctor does not print it — not claimed). Doctor reports
"NoMorals Core 0.1.0 profile=workstation", database integrity ok,
disk ok (103.5 GB free). The fresh home reports "schema v0 (latest
v96, 96 pending, read-only)" — the empty fresh home, consistent with
the v96 re-pin, not a regression. 8 ✗ rungs, the same environmental
provision-on-demand set as slices 51–52, none related to this slice:
`php-web` (no PHP runtime), `temurin-jdk`, `ghidra-headless`,
`unblob`, `binwalk` (probe-only, no binary channel), `tshark`
(probe-only), `frida`, `gdb`. Full log:
`~/workspace/cap-sweep-scratch/s53/logs-doctor.log`. (The head of
the log warns no LLM provider is configured, so this cell's doctor
runs on the scripted mock provider; that is environmental, not this
slice.)

## Leftovers (pre-existing on the base, not touched — out of scope)

- Same stale-snapshot shape, two more pins, both verified failing on
  the pristine base (`96 != 88` / `96 != 90`): 
  `tests/test_context_pass56.py::HandoffAndMigrationTests::test_migration_87_registered`
  pins `latest_version() == 88`, and
  `tests/test_gapfix_notif_dedupe.py::TestMigrationV90::test_v90_applies_and_indexes_dedupe`
  pins `latest_version() == 90`. Each is the same one-line re-pin
  this slice did for v89, but the task scoped this slice to the
  v89 test only — a follow-up slice re-pins these two the same way
  (or, better, considers pinning `latest_version()` against a single
  shared constant so the next migration does not stale three files
  at once).
- `test_writer_actor.py`'s four death tests now mirror
  `test_write_agents.py`'s `AgentsDeathTests` nearly verbatim (see
  §1 duplication note) — a later slice may de-duplicate via a shared
  helper, but must not drop the coverage.
- The file docstring still opens with the 2026-11-12 single-writer
  actor design narrative; it is historical context now, with the
  slice-53 NOTE at its foot recording the supersession. A later
  slice may rewrite the header, but the NOTE keeps it honest as is.
- Sibling preview lines with the split-`cmd()` shape from slice 51
  §2 (`runtime_group.py:12331-12333`, `12451`) — untouched, still
  slice 51's leftover.

## Files changed

- `tests/test_writer_actor.py` — `WriterDeathTests` re-targeted to
  the pool as `AgentsDeathTests` (`_kill_agents` via the space-claim
  patch, `restart_write_agents()`, pool death-error wording);
  lock-state writer pin changed to `startswith("nm-db-agent")`;
  `InterruptActorTests` → `InterruptAgentsTests`; stale actor
  wording in comments/docstring corrected with a slice-53 NOTE.
- `tests/test_gapfix_db_stall.py` — `latest_version()` pin 95 → 96
  with the renumber accounting in the comment.

No production code changed.
