# CAPS sweep — slice 67: de-duplicate `AgentsDeathTests` via a shared helper

Branch: `feat/games-classes-improve-slice67`, base `9a39e32` (slice 66
head). Worktree: `~/workspace/nomorals-2.0-gc-s67`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s67/`.

Slice-53 leftover: slice 53 re-targeted `test_writer_actor.py`'s four
death tests at the write-agents pool and noted they then mirror
`test_write_agents.py`'s `AgentsDeathTests` nearly verbatim —
deliberate at the time (the task forbids deleting the tests), with
de-duplication via a shared helper left as a later-slice option. This
slice does that de-duplication.

No production code changed anywhere in this slice: the change is
test-side only — one new shared helper module plus thin wrappers in
the two test files.

## 0. The diff: exactly one difference, and it is not behaviour

`diff` of the two `AgentsDeathTests` class bodies on the pristine base
(`tests/test_writer_actor.py:332-503` vs
`tests/test_write_agents.py:314-471`):

| # | Location | Actor file | Agents file | Verdict |
|---|---|---|---|---|
| 1 | Class header comment, 14 lines (`test_writer_actor.py:333-346`) | Slice-53 history comment: re-targeted from the single-writer actor (`WriterDeathTests` / `_kill_actor` / `restart_writer_actor`) to the pool; pool surface names; what the four tests still prove | No such comment (the class is the canonical pool suite, no re-target history to record) | **Kept inline, not shared** — file-specific history, not shared mechanics. It stays in `test_writer_actor.py` (with a slice-67 line added) and was never part of the duplication. |

Everything else — `_kill_agents` and all four test methods, comments,
thread scaffolding, sleeps, waits and every assertion — is
**byte-identical** between the two files. No test-name difference, no
assertion difference, no pool-kill-seam difference, no db-fixture
difference. There is therefore **no real behavioural difference** to
keep inline: nothing was forced into the helper, and nothing had to
stay out of it.

Evidence: `~/workspace/cap-sweep-scratch/s67/verify_bodies.py`
parses both files with `ast` and compares the five method bodies
after the mechanical `self` → `tc` rename (and the
`self._kill_agents(db)` → `kill_write_agents(tc, db)` call rewrite):
all five report IDENTICAL. Assertion inventory, original vs helper:
5 `assertEqual`, 4 `assertFalse`, 2 `assertIn`, 1 `assertRaises`,
7 `assertTrue` — and every string pin (`"write agents died"`,
`"write agents are dead"`, `"inline restart refused"`,
`"transaction was lost"`, `"writer_inline_restarts"`) present in
both. Not a single check was dropped.

## 1. The shared helper

New module `tests/write_agents_death.py`, following the repo's
existing convention for shared test helpers (plain, non-`test_`
modules under `tests/`, imported as `from tests.<name> import ...`,
e.g. `tests/frozen_clock.py` → `FrozenClockMixin`,
`tests/photo_testkit.py`). No existing shared helper defines
`test_*` methods, so the helper is plain functions the test methods
call, not a mixin:

- `kill_write_agents(tc, db)` — the pool-kill seam (the old
  `_kill_agents` body verbatim): patch the space's `claim` so the
  first claim still returns the trigger job and the next idle claim
  raises inside `_agent_run`; wait for the pool to die. (The
  explanatory `#` comment became a docstring; the code is unchanged.)
- `check_dead_agents_restart_inline(tc)` — dead agents restart
  inline on the write path; `writer_inline_restarts` stat == 1.
- `check_inline_restart_guard(tc)` — past the guard (3 inline
  restarts in 60s) the write path raises `StorageError`
  ("write agents are dead" + "inline restart refused"); the operator
  restart recovers and the row lands, count 4.
- `check_space_waiter_death(tc)` — a waiter queued in the space
  behind a live holder fails with "write agents died" when the pool
  is killed.
- `check_restart_mid_transaction(tc)` — a restart mid-transaction
  fails the owner's next call loudly with "transaction was lost";
  the lost row never lands; a fresh transaction works.

Each scenario takes the calling `TestCase` (`tc`) and uses
`tc.make_db()` for the file-backed db plus `tc.assert*` for the
checks, so it works from either file's `_FileDbTest` (both define
the same `make_db`). The db-fixture setup, thread scaffolding,
waits and assertions all moved into the helper, as the task allows.

Both `AgentsDeathTests` classes keep their own four `test_*`
methods — same names, same collected test IDs — now thin wrappers
calling the helper (`from tests import write_agents_death`). The
old `_kill_agents` method is gone from both classes (it lives in
the helper now); no other test in either file referenced it
(verified by grep). No import cleanup was needed: both files still
use `threading`, `time` and `StorageError` elsewhere.

Style note: the moved code keeps its original hand formatting.
`ruff format` would reflow it (and the rest of both files — the
HEAD versions of both files are already not `ruff format`-clean,
so formatting would be repo-wide noise, not a slice-67 change).
`ruff check` (lint) passes on all three touched files.

Net: 2 files changed, 22 insertions, 296 deletions, plus the new
helper module (~200 lines holding the previously duplicated ~150
lines once instead of twice).

## 2. Test numbers

Runner (all runs): `TMPDIR=~/workspace/cap-sweep-scratch/s67/tmp
~/.venv-s10/bin/python -m pytest <files> -p no:cacheprovider`
(`-q` swallowed the summary line in this cell, so runs use the
default verbosity for a countable summary).

| Run | Before (pristine base 9a39e32) | After |
|---|---|---|
| `test_writer_actor.py` | 20 passed | **20 passed** |
| `test_write_agents.py` | 23 passed | **23 passed** |
| Both files together | 43 passed | **43 passed, 0 failed** |
| Timing-sensitive subset ×3 (`AgentsDeathTests` + lock-state + interrupt, 7 tests per file, 14 per run) | — | **14 passed ×3** (9.29s / 8.07s / 8.01s) |
| Neighbours `test_db_lock_handoff.py` + `test_holderfix.py` + `test_dbstal_fix.py` + `test_gapfix_db_stall.py` + `test_storage.py` + `test_migration_v95_renumber.py` | — | **152 passed, 0 failed** |

Logs: `~/workspace/cap-sweep-scratch/s67/baseline_both.log`,
`baseline_writer_actor.log`, `baseline_write_agents.log`,
`after_both.log`, `after_timing_1/2/3.log`,
`after_neighbours.log`, probe `verify_bodies.py`.

No flakiness introduced: the timing-sensitive subset passes 3× in a
row with no retries or sleeps added — the helper moves the original
waits verbatim.

## 3. Boot check (honest)

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s67/boot_home`), rebuilt venv:
**exit 0** (log `boot.log`). It does **not** print "Devon: ready"
— `doctor` does not print that line, so no such claim is made.
What it says: `NoMorals Core 0.1.0 profile=workstation`, database at
the isolated home, `schema v0 (latest v96, 96 pending, read-only —
nm doctor --migrate applies), 0 tables, integrity ok`, `executor: 3
process workers, pools on`, `disk: 101.1GB free`. Warnings, all
expected in an isolated home: no LLM provider configured, so Devon
runs on the scripted mock provider; native libs (`libvecsim.so`,
`libmlptrain.so`, `libbpe.so`, `libmemextract.so`) not built, pure-
Python fallback. The `✗` rungs in the report are all
not-yet-provisioned on-demand engines (PHP runtime, Temurin JDK,
Ghidra, unblob, binwalk, tshark, frida, gdb), not failures.

## Leftovers

- None from this slice: the slice-53 leftover is closed — the two
  mirrors are now one helper plus wrappers, with every assertion
  preserved and proven by the AST check and the unchanged test
  counts.
- The slice-53 doc's "point this file at the shared helper" pointer
  is now satisfied; no doc update to slice 53 was made (slice docs
  are per-slice records).
