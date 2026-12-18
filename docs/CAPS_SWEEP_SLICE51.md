# CAPS sweep — slice 51: slice-49 leftover failures

Branch: `feat/games-classes-improve-slice51`, base `01f904e` (slice 50
head). Worktree: `~/workspace/nomorals-2.0-gc-s51`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s51/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_caps_slice30.py::test_registry_totals_after_slice30` (stale snapshot) | Fixed (test-side re-pin) — live registry is 1001 / 260 / 283, fully accounted for |
| 2 | `test_group_backup.py::test_restore_preview_then_yes_applies` | Fixed (production) — the preview backticked only `/gbackup restore`, leaving the group, id and `yes` outside the copyable span |
| 2b | `test_group_backup.py::test_ensure_group_backup_job_is_idempotent` (blast radius, found in baseline) | Fixed (test-side) — `ensure_job` returns a status dict on every path, never the stored job object |
| 3 | `test_db_lock_handoff.py::test_statement_watchdog_interrupts_long_statement` | Fixed (test-side mechanism) — the test patched module constants that are constructor defaults only; the watchdog reads instance attributes. Probe proves the watchdog itself works (fires at 2.5s with kwargs) |
| 3b | `test_write_agents.py::test_second_transaction_fails_fast_naming_holder` (neighbour, found in regression run) | Fixed (test-side, same class as #3) — `_WRITE_LOCK_TIMEOUT_S` patch is a no-op after construction; the idle-with-waiter reaper (1s bound, 5s poll) freed the holder first, so the begin succeeded instead of failing fast |

All three assigned items reproduce on the pristine base first (see
§0), and all three are green after. No production behaviour changed
except the one preview line in #2 (a rendering fix, not a behaviour
change: the apply path itself was already correct — step 2 of the
test passed on the base, only the preview's command string failed).

## 0. Baselines (pristine base 01f904e, before any edit)

Reproduce (from the worktree root; `TMPDIR` set because /tmp is a
512 MB tmpfs):
`TMPDIR=~/workspace/cap-sweep-scratch/s51/tmp ~/.venv-s10/bin/python -m pytest tests/test_caps_slice30.py::test_registry_totals_after_slice30 tests/test_group_backup.py::TestGroupBackupHandleControl::test_restore_preview_then_yes_applies tests/test_db_lock_handoff.py::HolderErrorTests::test_statement_watchdog_interrupts_long_statement -q -p no:cacheprovider`
— all three FAILED.

Full-file baselines (same runner):

| File(s) | Total | Passed | Failed |
|---|---|---|---|
| `test_caps_slice30.py` + `test_group_backup.py` | 55 | 52 | 3 (`test_registry_totals_after_slice30`, `test_ensure_group_backup_job_is_idempotent`, `test_restore_preview_then_yes_applies`) |
| `test_db_lock_handoff.py` | 12 | 11 | 1 (`test_statement_watchdog_interrupts_long_statement`) |

## 1. Registry totals snapshot (stale test, registry correct)

Failure on the base: `assert 1001 == 999`
(`tests/test_caps_slice30.py:157`).

Live registry, read directly (`caps_data()` in the test module):
**count 1001, unlimited 260, protective 283, unavailable []** —
exactly the values slice 49 re-pinned `test_caps_slice33.py` to.
Area diffs vs the slice-30 `EXPECTED_AREAS`: only `chat-jobs` 0 → 1
and `documents` 10 → 11. The three new registrations, verified live:

- `NM_CHAT_JOB_MAX_ELAPSED_S` (slice 36, chat-jobs, default 0,
  unlimited) — `nomorals/agents/partner/chat_jobs.py`.
- `NM_DOCUMENTS_READ_MAX_CHARS` (slice 45, documents, default 0,
  unlimited) — `nomorals/documents/limits.py`.
- `NM_SKILL_MAX_DESCRIPTION` flipped finite → 0 by slice 44 (align
  skill enforcement defaults), adding the third unlimited;
  protective count unchanged at 283.

Fix (test-side): totals re-pinned 999 → 1001, 257 → 260,
`EXPECTED_AREAS` documents 10 → 11 plus `"chat-jobs": 1`, docstring
records the accounting, mirroring slice 49's slice-33 re-pin.

## 2. Restore preview command not copyable (production)

Failure on the base (`tests/test_group_backup.py:604`):
the preview text contained
``to apply it: `/gbackup restore` g1 20261216-125840-6636a1 yes``
but the test expects the contiguous
`/gbackup restore g1 <backup_id> yes`.

Root cause: `nomorals/agents/partner/runtime_group.py:12420`
(`_gbackup_restore`) wrapped only `/gbackup restore` in `cmd()`,
leaving the group token, backup id and `yes` outside the code span.
`cmd()` (`nomorals/social/chat/typography.py:450`) exists precisely
so a command is "mono and copyable" — and the standing rule is that
each single command must be marked up so it can be copied on its own
and pasted directly. The copyable text here was an incomplete
command. The apply path itself was fine (step 2 of the test passed
on the base); only the preview instruction was wrong.

Fix (production): the whole apply command goes through one `cmd()`
call:
`cmd(f"/gbackup restore {words[1]} {backup_id} yes")`.

### 2b. `ensure_group_backup_job` idempotence (blast radius)

Failure on the base, alone and in the full file
(`tests/test_group_backup.py:503`):
`AttributeError: 'dict' object has no attribute 'id'` on
`second.id`. The test comment claimed the second call "returns the
existing job object". `ensure_job`
(`nomorals/scheduler/ensure.py`, docstring: "returns a status dict.
`status` is `created` | `updated` | `unchanged`") returns a status
dict on **every** path — create, unchanged and updated — never the
stored job object. (Slice 49 §7's description of the unchanged path
returning the stored job object was written against the older
contract.) Fix (test-side): compare `second["id"]` /
`second["name"]` and pin `second["status"] == "unchanged"`,
mirroring slice 49's roster-diff fix.

## 3. Statement watchdog never fires under the test's patch (test mechanism wrong, watchdog code correct)

Failure on the base: the worker thread was still alive after the
20s `join` (`tests/test_db_lock_handoff.py:275`); the log shows only
the slow-query warning at 45.56s — the watchdog never fired.

Root cause: the test patched the module constants
`nomorals.storage.db._STALE_STMT_S` (2.0) and
`_WATCHDOG_POLL_S` (0.5) **after** constructing the db. Those
constants are read exactly once, as `Database.__init__` defaults
(`db.py:402-407`); the watchdog daemon reads the instance
attributes `self._db.stmt_interrupt_s` / `self._db.watchdog_poll_s`
(`db.py:3050, 3065`) on every poll. The patch was a no-op: the live
db kept the 300s bound / 5s poll, so the watchdog could not fire
inside the test's 20s window. The test and the watchdog both landed
in the same initial commit (`e6a9545`), so this mechanism never
worked — the test encoded an assumption that never held.

Proof the watchdog code is correct (probe
`~/workspace/cap-sweep-scratch/s51/probe_watchdog.py`, same
scenario, db built with `stmt_interrupt_s=2.0,
watchdog_poll_s=0.5`): the watchdog fires at 2.5s
("interrupting stmt job held by thread writer-stuck for 2.5s (past
the 2s statement bound)"), the worker gets `interrupted`, the lock
is freed, and a fresh transaction inserts and reads back the row.

Fix (test-side): the db is constructed with the kwargs — the
documented "Configurable bounds" seam — with a comment recording
why patching the module constants cannot work. No production change:
making the daemon read module globals live would break per-instance
configuration, which the constructor kwargs exist to provide.
Repeated 3× after the fix: pass, pass, pass (each ~3.5s; the
interrupt is daemon-driven, not a sleep, so no new flakiness is
introduced).

### 3b. Same class in a neighbour: `test_write_agents.py::test_second_transaction_fails_fast_naming_holder`

Found in the neighbour regression run, failing alone on the current
tree — and `git diff` shows neither `db.py` nor
`test_write_agents.py` was touched by this slice, so it is
pre-existing, not a regression. Same mechanism: the test patched
`_WRITE_LOCK_TIMEOUT_S` (0.5) after construction; `transaction()`
waits on the instance attribute (`db.py:909, 992, 1116, 1517`), so
the begin waited the default 30s — and the idle-with-waiter reaper
(1s bound, first poll at 5s) rolled the idle holder's transaction
back first, so the begin **succeeded** instead of failing fast and
the holder thread then died at transaction exit with the watchdog
rollback error (unhandled thread exception). Fix (test-side, same
pattern): `Database(":memory:", write_lock_timeout_s=0.5)`; the
begin now fails at 0.5s naming the holder, before the first reaper
poll.

## Test numbers

| Run | Before (pristine base) | After |
|---|---|---|
| `test_caps_slice30.py` + `test_group_backup.py` | 52 passed, 3 failed (55) | **55 passed, 0 failed** |
| `test_db_lock_handoff.py` | 11 passed, 1 failed (12) | **12 passed, 0 failed** |
| `test_statement_watchdog_interrupts_long_statement` ×3 repeats | fail | pass ×3 |
| Neighbours `test_caps_slice33.py` + `test_group_roster_diff.py` + `test_write_agents.py` | 95 passed, 1 failed (96) | **96 passed, 0 failed** |

Logs: `~/workspace/cap-sweep-scratch/s51/baseline_*.log`,
`after_*.log`, `after_neighbours2.log`.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s51/boot-home`):
**exit 0**. The line "Devon: ready" does **not** appear anywhere in
the output (doctor does not print it — not claimed). Doctor reports
"NoMorals Core 0.1.0 profile=workstation", database integrity ok,
disk ok (103.8 GB free). 8 ✗ rungs, the same environmental
provision-on-demand set as slice 49, none related to this slice:
`php-web` (no PHP runtime), `temurin-jdk`, `ghidra-headless`,
`unblob`, `binwalk` (probe-only, no binary channel), `tshark`
(probe-only), `frida`, `gdb`. Full log:
`~/workspace/cap-sweep-scratch/s51/logs-doctor.log`. (The isolated
home reports schema v0 with 96 pending migrations, read-only — that
is the empty fresh home, not a regression.)

## Leftovers (pre-existing on the base, not touched — out of scope)

- `tests/test_holderfix.py` — 3 failures, same root-cause class as
  §3 (§3b): `WatchdogReapTests` / `DeadOwnerReapTests` patch
  `_STALE_TXN_REAP_S` / `_WATCHDOG_POLL_S` after construction, but
  the reaper reads the instance attributes (`db.py:2955, 2968`), so
  the patches are no-ops. The file's own docstring claims "both are
  read at call time, so the patch shortens the wait" — that claim is
  wrong for the reaper (and for the statement watchdog, §3). Same
  fix pattern as §3 applies (constructor kwargs:
  `stale_txn_reap_s`, `idle_txn_reap_s`, `watchdog_poll_s`), but
  the file was not in this slice's scope. Failing tests:
  `test_live_owner_transaction_is_not_reaped`,
  `test_live_stale_transaction_is_reaped_by_watchdog`,
  `test_watchdog_rollback_is_loud_at_transaction_exit`.
  Verified failing identically before this slice's changes
  (baseline run) and untouched by them.
- Same no-op patch pattern also survives in passing tests
  (`test_write_agents.py:561, 612, 651` and
  `test_writer_actor.py:544, 595, 634` patch `_WATCHDOG_POLL_S`;
  `test_db_lock_handoff.py:231` patches `_WRITE_LOCK_TIMEOUT_S`)
  — they pass today (the reaper/watchdog behaviour they rely on
  happens to land inside the default bounds, or the assertion does
  not depend on the patched value), but the patches do nothing and
  will mislead the next reader. Worth a sweep in a later slice, not
  this one.
- Sibling preview lines with the same split-`cmd()` shape as §2
  (`runtime_group.py:12331-12333` list-card "restore:" hint,
  `12451` schedule usage) still backtick only the command head.
  They are usage hints, not the apply instruction, and no test
  covers them; left for the same reason — this slice fixes the
  failing test's line only.

## Files changed

- `nomorals/agents/partner/runtime_group.py` — `_gbackup_restore`
  preview: whole apply command in one `cmd()` span.
- `tests/test_caps_slice30.py` — totals re-pin (1001/260/283),
  `EXPECTED_AREAS` documents 10 → 11, chat-jobs 0 → 1.
- `tests/test_group_backup.py` — idempotence test compares status-dict
  fields; restore-preview test unchanged (production fix).
- `tests/test_db_lock_handoff.py` — watchdog test builds the db with
  `stmt_interrupt_s=2.0, watchdog_poll_s=0.5` instead of patching
  module constants.
- `tests/test_write_agents.py` — fail-fast test builds the db with
  `write_lock_timeout_s=0.5` instead of patching the module constant.
