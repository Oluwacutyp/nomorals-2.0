# CAPS sweep — slice 52: the no-op module-constant patch class

Branch: `feat/games-classes-improve-slice52`, base `edd1e6f` (slice 51
head). Worktree: `~/workspace/nomorals-2.0-gc-s52`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s52/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_holderfix.py`: 3 failures (slice-51 leftover) | Fixed (test-side mechanism) — same kwargs pattern as slice 51 §3/§3b; docstring corrected |
| 2 | Surviving no-op patches in passing tests (`test_write_agents.py:561/612/651`, `test_writer_actor.py:544/595/634`, `test_db_lock_handoff.py:231`) | All 7 proven no-ops, all converted to constructor kwargs, all still pass — and now genuinely exercise their bounds (negative controls below) |
| 3 | Widened sweep: every other patch of a `db.py` module constant in the test tree | db.py family fully fixed: 2 more failing tests found and fixed (`test_dbstal_fix.py:60`, `test_writer_actor.py:209`, same class); 1 patch proven EFFECTIVE and left alone (`_INLINE_RESTART_MAX`, read at call time); reads-only uses need no change |

No production code changed anywhere in this slice: every fix is a
test-mechanism fix. The production code was already correct in every
case — the tests were steering it through a seam that does not exist.

## The mechanism (one root cause for all of it)

`Database.__init__` (`nomorals/storage/db.py:401-407`) reads the
module constants exactly once, as constructor defaults:

```python
write_lock_timeout_s: float = _WRITE_LOCK_TIMEOUT_S,   # 30.0
stmt_interrupt_s:     float = _STALE_STMT_S,            # 300.0
stale_txn_reap_s:     float = _STALE_TXN_REAP_S,        # 300.0
idle_txn_reap_s:      float = _IDLE_TXN_REAP_S,         # 10.0
idle_txn_reap_waiting_s: float = _IDLE_TXN_REAP_WAITING_S,  # 1.0
watchdog_poll_s:      float = _WATCHDOG_POLL_S,         # 5.0
```

and stores them as instance attributes. Everything downstream reads
the instance attributes: the reaper
(`db.py:2955, 2968` — `self._db.stale_txn_reap_s`,
`self._db.idle_txn_reap_s` / `idle_txn_reap_waiting_s`), the
statement watchdog (`db.py:3050, 3065` —
`self._db.watchdog_poll_s`, `self._db.stmt_interrupt_s`), and
`transaction()` / the write path (`db.py:909, 992, 1116, 1517` —
`self.write_lock_timeout_s`). Patching the module constants after a
db exists therefore changes nothing the running db can see. The one
exception in the family is `_INLINE_RESTART_MAX`, which
`_inline_restart_allowed` reads from the module global at call time
(`db.py:787`) — see §3.

Probe `~/workspace/cap-sweep-scratch/s52/probe_holderfix_noop.py`
proves it end to end (log `probe_holderfix_noop.log`):

- With `_STALE_TXN_REAP_S=1.0`, `_WATCHDOG_POLL_S=0.2`,
  `_WRITE_LOCK_TIMEOUT_S=0.5` patched in, the live db still reports
  `stale_txn_reap_s=300.0`, `watchdog_poll_s=5.0`,
  `write_lock_timeout_s=30.0`.
- Behaviour under the patch: a stale transaction is still held after
  4s past the "patched" 1s bound (`lock_state()` still names the
  holder); a `transaction()` begin against a live holder SUCCEEDS
  (the idle-with-waiter reaper frees the holder at ~5s) instead of
  failing fast at 0.5s.
- Same scenarios with constructor kwargs: the watchdog reaps the
  stale txn at ~1s (both loud failures, row never lands) and the
  begin raises after 0.5s naming the holder.

## 0. Baselines (pristine base edd1e6f, before any edit)

Runner (all runs): `TMPDIR=~/workspace/cap-sweep-scratch/s52/tmp
~/.venv-s10/bin/python -m pytest <files> -q -p no:cacheprovider`.

| File | Total | Passed | Failed |
|---|---|---|---|
| `test_holderfix.py` | 10 | 7 | 3 |
| `test_dbstal_fix.py` | 7 | 6 | 1 |
| `test_db_lock_handoff.py` | 12 | 12 | 0 |
| `test_write_agents.py` | 23 | 23 | 0 |
| `test_writer_actor.py` | 23 | 17 | 6 |

Baseline failures (all reproduced first, before any edit):

- `test_holderfix.py`: `test_live_owner_transaction_is_not_reaped`
  (`AssertionError: StorageError not raised` — the begin succeeded
  after the idle reaper freed the holder);
  `test_live_stale_transaction_is_reaped_by_watchdog`
  (`outcome was ['NO ERROR — silently de-transactionalized']`, 1 != 2);
  `test_watchdog_rollback_is_loud_at_transaction_exit`
  (`outcome was []`, 0 != 1).
- `test_dbstal_fix.py::test_second_transaction_fails_fast_naming_holder`
  (`StorageError not raised`, 5.01s — the idle-with-waiter reaper
  freed the holder at ~5s; found by the §3 sweep, same class).
- `test_writer_actor.py`: `test_second_transaction_fails_fast_naming_holder`
  (same, 5.01s; found by the §3 sweep) plus 5 stale-actor-API
  failures that are NOT this class (see Leftovers).

Baseline timings that already betray the no-ops (the "patched"
bounds never applied): `test_holder_error_names_sql_and_is_not_retryable`
30.52s despite a "0.5s" patch; `test_idle_transaction_reclaimed_space_write_lands`
5.01s despite a "0.2s" poll patch (the waiter lands at the default
5s poll, not at ~1s).

## 1. `test_holderfix.py`: 3 failures (slice-51 leftover)

Fix (test-side, same pattern as slice 51 §3/§3b): the bounds are
constructor kwargs now.

- `WatchdogReapTests`: `_patch_watchdog()` (a `mock.patch.multiple`
  of `_STALE_TXN_REAP_S` / `_WATCHDOG_POLL_S`) is replaced by
  `_watchdog_db()` returning
  `Database(":memory:", stale_txn_reap_s=1.0, watchdog_poll_s=0.2)`.
  The class docstring is corrected: it claimed "both are read at
  call time, so the patch shortens the wait" — that is wrong, for
  the reaper and for the statement watchdog. The corrected docstring
  records the read-once-as-defaults mechanism and the slice-52 fix.
- `test_live_owner_transaction_is_not_reaped`: db built with
  `write_lock_timeout_s=0.5`; the begin now fails at 0.5s naming the
  holder, before the first reaper poll.
- The other `_WRITE_LOCK_TIMEOUT_S` patches in the file were no-ops
  too, so they were converted in the same pass rather than left to
  mislead the next reader (this is the §3 sweep applied inside the
  file): `test_keyboard_interrupt_in_transaction_rolls_back` and
  `test_keyboard_interrupt_in_nested_transaction_rolls_back_to_savepoint`
  (0.5s backstop), `test_dead_owner_transaction_is_reaped` (0.5s
  backstop — if the dead-owner reap ever regresses, the execute now
  fails at 0.5s naming the dead holder instead of succeeding after a
  30s wait), `test_dead_owner_pending_victim_drains` (5.0s bound on
  the victim's wait). `_mem_db()` / `_dead_owner_db()` take
  `**kwargs` passthrough. The now-unused `mock` import is removed
  and the remaining "patched …" wording in comments is corrected.

Negative controls (probe `probe_timeout_negctrl.py`, log
`probe_timeout_negctrl.log`):

- Same watchdog scenario with `stale_txn_reap_s=300.0`:
  `outcome == ['NO ERROR — silently de-transactionalized']` — the
  test's `assertEqual(len(outcome), 2)` would fail, exactly the
  baseline failure shape. The 1.0s kwarg is load-bearing.
- Same live-owner scenario with `write_lock_timeout_s=0.0`
  (unlimited): the begin SUCCEEDS after 5.0s (reaper frees the
  holder first) — `assertRaises(StorageError)` would fail, exactly
  the baseline failure shape.

Result: **10/10 pass, 3× in a row** (logs `after_holderfix_1/2/3.log`).

## 2. Surviving no-op patches in passing tests

Each site was proven a no-op first (probe §0, plus its baseline
duration), converted to the constructor-kwarg form, and given a
negative control proving the converted test now exercises its bound.

### 2a. `test_write_agents.py` / `test_writer_actor.py`: idle-watch trio

Sites: `test_write_agents.py:566/617/656`,
`test_writer_actor.py:543/594/633` — each patches
`_IDLE_TXN_REAP_S` + `_WATCHDOG_POLL_S` after construction.
`_mem_db()` takes `**kwargs` in both files; the
`IdleHolderReapTests` class docstrings ("The bounds are patched
small here…") are corrected the same way. The now-unused `mock`
import is removed from `test_writer_actor.py` (`test_write_agents.py`
still uses `mock.patch.object` elsewhere, so its import stays).

- `test_idle_transaction_reclaimed_space_write_lands` /
  `test_idle_transaction_reclaimed_queued_write_lands`:
  `idle_txn_reap_s=1.0, idle_txn_reap_waiting_s=1.0,
  watchdog_poll_s=0.2`. The waiting bound is pinned explicitly
  because it — not `idle_txn_reap_s` — is the bound that fires when
  a waiter is queued (default already 1.0s, so no behaviour change,
  but the next reader can see which bound governs). The waiter now
  lands in **1.00s** (probe A; baseline with the no-op patch: 5.01s).
- `test_active_transaction_not_reaped_by_idle_watch`:
  `idle_txn_reap_s=1.0, watchdog_poll_s=0.2`.
- `test_inflight_statement_not_reaped_by_idle_watch`:
  `idle_txn_reap_s=0.5, watchdog_poll_s=0.1`.

Negative controls (probe `probe_idle_watch_negctrl.py`, log
`probe_idle_watch_negctrl.log`, scenarios mirror the tests exactly):

- A: same reclaim scenario with long bounds (idle 300, waiting 300,
  poll 5): the waiter is still alive after the 10s join —
  `assertFalse(w.is_alive())` would fail.
- B: same active-txn shape with `idle_txn_reap_s=0.1` (< the 0.3s
  inter-statement gaps): the txn is reaped mid-work, outcome
  `['transaction was rolled back by the stale-transaction watchdog;
  the transaction was lost']`, 0 rows — the test would fail, so the
  1.0s bound is load-bearing (under the default 10s bound the test
  would pass spuriously even with a broken idle clock, since the
  whole holder run is only ~3s).
- C: same kwargs but an idle sleep instead of an in-flight statement:
  the txn IS reaped at 0.5s — the bound is live, and the real test
  passes only because of the in-flight guard, which holds even at
  `idle_txn_reap_s=0.05` (probe C-neg2). The test pins the guard,
  and the kwargs make the bound real while the guard does the work.

### 2b. `test_db_lock_handoff.py:231`

`test_holder_error_names_sql_and_is_not_retryable` patched
`_WRITE_LOCK_TIMEOUT_S=0.5` after construction and took **30.52s**
on the base — the begin waited the full default 30s. Now
`_mem_db(write_lock_timeout_s=0.5)`; the test passes and no longer
appears in the slowest list (fails fast at ~0.5s). Negative control
(probe F in `probe_timeout_negctrl.py`): with
`write_lock_timeout_s=0.0` the begin thread is still blocked after
5s — `assertRaises` would never fire. The now-unused `mock` import
is removed.

### 2c. Failing neighbours in the same class (found by the §3 sweep)

- `test_dbstal_fix.py::test_second_transaction_fails_fast_naming_holder`
  — same test name slice 51 §3b fixed in `test_write_agents.py`,
  here in the dbstall suite itself, failing on the base
  (`StorageError not raised`, 5.01s). Same fix:
  `_mem_db(write_lock_timeout_s=0.5)`. The now-unused `mock` import
  is removed. (Side note: the old `WatchdogReapTests` docstring's
  claim that "the dbstall suite patches `_WRITE_LOCK_TIMEOUT_S`" as
  a working example was doubly wrong — the dbstall suite's own patch
  was a no-op and its test was failing.)
- `test_writer_actor.py::BoundedAcquireTests::test_second_transaction_fails_fast_naming_holder`
  — the actor-file twin, failing on the base the same way. Same fix:
  `_mem_db(write_lock_timeout_s=0.5)`.

## 3. Widened sweep: every other patch of a `db.py` module constant

Grep over `tests/*.py` for `_STALE_*`, `_WATCHDOG_*`,
`_WRITE_LOCK_*`, `_IDLE_*`, `_LOCK_RETRY*`, `_INLINE_RESTART*`,
`_SLOW_QUERY*` (plus `monkeypatch.setattr` / `patch.object` on the
db module). Complete inventory:

| Site | Constant | Verdict |
|---|---|---|
| `test_holderfix.py:71,96,152,182,239` | `_WRITE_LOCK_TIMEOUT_S` | No-op → converted (§1) |
| `test_holderfix.py:297-298` | `_STALE_TXN_REAP_S`, `_WATCHDOG_POLL_S` | No-op → converted (§1) |
| `test_write_agents.py:566,617,656` | `_IDLE_TXN_REAP_S`, `_WATCHDOG_POLL_S` | No-op → converted (§2a) |
| `test_writer_actor.py:543,594,633` | `_IDLE_TXN_REAP_S`, `_WATCHDOG_POLL_S` | No-op → converted (§2a) |
| `test_writer_actor.py:209` | `_WRITE_LOCK_TIMEOUT_S` | No-op, failing → converted (§2c) |
| `test_db_lock_handoff.py:232` | `_WRITE_LOCK_TIMEOUT_S` | No-op, slow → converted (§2b) |
| `test_dbstal_fix.py:60` | `_WRITE_LOCK_TIMEOUT_S` | No-op, failing → converted (§2c) |
| `test_caps_slice30.py:375` | `_INLINE_RESTART_MAX` | **EFFECTIVE — left alone.** `monkeypatch.setattr(db_mod, "_INLINE_RESTART_MAX", 0)` flips `_inline_restart_allowed()` from False to True in the same test, because the guard reads the module global at call time (`db.py:785-787`). No constructor kwarg exists for it, and none is needed. |
| `test_storage.py:227,232,255` | `_LOCK_RETRY_ATTEMPTS`, `_LOCK_RETRY_MAX_DELAY_S` | Reads, not patches — assertions that behaviour matches the constants. No change. |
| `test_storage_persistence_d.py:286,290` | (none — already kwargs) | Already uses the constructor-kwarg form (`slow_query_threshold_s=...`). No change. |

No other family turned up: no patches of `_STALE_STMT_S`,
`_IDLE_TXN_REAP_WAITING_S`, `_LOCK_RETRY_ATTEMPTS`,
`_INLINE_RESTART_WINDOW_S`, or any other `db.py` constant anywhere
in the test tree. The db.py family is fully swept; there is no
leftover grep family to record.

## Test numbers

| Run | Before (pristine base) | After |
|---|---|---|
| `test_holderfix.py` | 7 passed, 3 failed (10) | **10 passed, 0 failed** |
| `test_dbstal_fix.py` | 6 passed, 1 failed (7) | **7 passed, 0 failed** |
| `test_db_lock_handoff.py` | 12 passed, 0 failed | **12 passed, 0 failed** (holder-error test 30.52s → ~0.5s) |
| `test_write_agents.py` | 23 passed, 0 failed | **23 passed, 0 failed** (idle-reclaim test 5.01s → 1.01s) |
| `test_writer_actor.py` | 17 passed, 6 failed (23) | **18 passed, 5 failed** — the 1 fixed is the fail-fast test; the 5 remaining are the pre-existing stale-actor-API failures, byte-identical causes (see Leftovers) |
| Timing-sensitive converted tests ×3 (`WatchdogReapTests` + live-owner + both idle-watch trios + holder-error + both fail-fast tests; 16 tests) | — | **pass ×3, pass ×3, pass ×3** (logs `after_timing_1/2/3.log`) |
| Neighbours `test_storage.py` + `test_gapfix_db_stall.py` | — | **117 passed, 1 failed (118)** — the 1 failure is a pre-existing stale migration-count assertion, unrelated (see Leftovers) |

Logs: `~/workspace/cap-sweep-scratch/s52/baseline_*.log`,
`after_holderfix_*.log`, `after_batch1.log`, `after_batch2.log`,
`after_timing_*.log`, `after_neighbours.log`, probes
`probe_holderfix_noop.py`, `probe_idle_watch_negctrl.py`,
`probe_timeout_negctrl.py` (+ `.log` for each).

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s52/boot-home`):
**exit 0**. The line "Devon: ready" does **not** appear anywhere in
the output (doctor does not print it — not claimed). Doctor reports
"NoMorals Core 0.1.0 profile=workstation", database integrity ok,
disk ok (103.7 GB free). 8 ✗ rungs, the same environmental
provision-on-demand set as slice 51, none related to this slice:
`php-web` (no PHP runtime), `temurin-jdk`, `ghidra-headless`,
`unblob`, `binwalk` (probe-only, no binary channel), `tshark`
(probe-only), `frida`, `gdb`. Full log:
`~/workspace/cap-sweep-scratch/s52/logs-doctor.log`. (The isolated
home reports schema v0 with 96 pending migrations, read-only — that
is the empty fresh home, not a regression. Note the head of the log
warns no LLM provider is configured, so this cell's doctor runs on
the scripted mock provider; that is environmental, not this slice.)

## Leftovers (pre-existing on the base, not touched — out of scope)

- `test_gapfix_db_stall.py::TestMigrationV89::test_v89_applies_and_indexes_news_delivery`
  fails in the neighbour run (`AssertionError: 96 != 95` at
  `test_gapfix_db_stall.py:120`: the test pins
  `latest_version() == 95`, a v96 migration has since landed).
  Pre-existing and unrelated to this slice: the slice changes zero
  production files and neither neighbour file imports any of the
  five changed test files. Same stale-snapshot shape slice 51 fixed
  for the registry totals — a re-pin for a later slice, not this one
  (this slice is the no-op-patch sweep only).
- `test_writer_actor.py`: 5 failures, same on the base and after
  this slice (byte-identical causes). **Different root-cause family**
  — not the no-op patch class: the file's tests assume the
  2026-11-12 single-writer-actor design, but production
  `Database` now runs the 2026-12-09 write-agents pool:
  - `WriterDeathTests` ×4 fail with
    `AttributeError: 'Database' object has no attribute
    '_ensure_writer'` (×3) and `... has no attribute
    'restart_writer_actor'. Did you mean: 'restart_write_agents'?`
    (×1). Tests: `test_dead_writer_restarts_inline_on_the_write_path`,
    `test_inline_restart_guard_goes_loud_on_rapid_deaths`,
    `test_queued_waiter_gets_the_death_error`,
    `test_restart_mid_transaction_is_loud_not_silent`.
  - `BoundedAcquireTests::test_lock_state_names_owner_thread_and_writer`
    expects `writer_thread == "nm-db-writer"` but the live value is
    `"nm-db-agent-0"` (baseline) / `"nm-db-agent-2"` (after — agent
    index varies, same cause).
  - Fixing these means re-targeting the tests at the agents pool
  (the way `test_write_agents.py`'s `AgentsDeathTests` already are),
  or restoring the actor API — a design decision, not a patch
  conversion. Left for a later slice.
- `tests/test_holderfix.py` still says (file docstring) "The one
  agents-level test (loop-top branch) is the exception" — untouched,
  still true.
- Sibling preview lines with the split-`cmd()` shape from slice 51
  §2 (`runtime_group.py:12331-12333`, `12451`) — untouched, still
  slice 51's leftover.

## Files changed

- `tests/test_holderfix.py` — watchdog bounds via `_watchdog_db()`
  kwargs, write-lock bounds via `_mem_db(...)` kwargs, docstring
  corrected, `mock` import removed.
- `tests/test_write_agents.py` — idle-watch trio via `_mem_db(...)`
  kwargs (waiting bound pinned explicitly), class docstring
  corrected.
- `tests/test_writer_actor.py` — same idle-watch trio, plus the
  fail-fast test via `write_lock_timeout_s=0.5`; `mock` import
  removed.
- `tests/test_db_lock_handoff.py` — holder-error test via
  `write_lock_timeout_s=0.5`; `mock` import removed.
- `tests/test_dbstal_fix.py` — fail-fast test via
  `write_lock_timeout_s=0.5`; `mock` import removed.

No production code changed.
