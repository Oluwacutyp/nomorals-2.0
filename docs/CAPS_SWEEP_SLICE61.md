# CAPS sweep — slice 61: slice-60 leftovers (two unified-scheduler failures)

Branch: `feat/games-classes-improve-slice61`, base `e9efe01` (slice 60 head).
Worktree: `~/workspace/nomorals-2.0-gc-s61`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s61/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_ensure_idempotent_same_spec` (`assert second is first`) | Fixed — test-side, stale identity assumption. `ensure_unified_scheduler_job` delegates to the shared `ensure_job`, whose slice-59 contract is equality/status-only, not identity. Same fix shape slice 59 applied to the other four registrar tests. |
| 2 | `test_tick_tool_builds_stack_from_home_when_boot_never_ran` (`fired == 0`, expected 1) | Fixed — **production gap, not a test problem.** The tick tool's fallback built a fresh stack from home but registered no mission handlers on it; handlers are in-memory callables, so every due mission deferred forever. The fallback now re-registers the production mission handlers (`register_mission_handlers`, factored out of `register_boot_autonomy`). The test now uses a production-shaped `notify_owner` mission. |

Both failures were reproduced on the pristine base first, exactly as
slice 60 left them. Neither turned out to be what the brief
hypothesised for item 2 (no missing home file, no wrong home
resolution, no boot-flag gating — the stack WAS built and the mission
WAS seen).

## 1. Ensure identity — the slice-59 contract covers this test

Baseline (pristine base, alone): **1 failed**
(`AssertionError: assert {...} is {...}` at
`tests/test_gapfix_unified_scheduler.py:120`, `assert second is
first`).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s61/tmp ~/.venv-s10/bin/python -m pytest tests/test_gapfix_unified_scheduler.py::test_ensure_idempotent_same_spec -p no:cacheprovider`

Evidence the contract covers it (no probe needed — the code says it
directly):

- `ensure_unified_scheduler_job`
  (`nomorals/autonomy/unified.py:595-608`) is a thin delegate: it
  calls the shared `ensure_job(scheduler, UNIFIED_SCHEDULER_JOB,
  spec, "tool", {...}, routine=True)` and nothing else. There is no
  separate ensure path here, and no identity promise anywhere on it.
- The shared `ensure_job` (`nomorals/scheduler/ensure.py:207-211`)
  carries slice 59's contract note: "this returns a status *dict*,
  not the stored job object — identity across calls is not promised.
  The canonical scheduler builds a fresh dict on every return path
  and this duck path returns a copy on create, so callers must
  compare by ``id``/``status``, never by ``is``."
- The duck path confirms it in the test's own failure output: the
  first call returned `{'id': 'job-0', 'already_scheduled': False,
  ...}` (a copy with `status="created"`), the second returned the
  stored row with `status="unchanged"`, `already_scheduled=True`.
  Identity can never hold across those two shapes — exactly the
  slice-59 finding.
- This is the fifth registrar test with the stale assumption (slice
  59 fixed quiz, share, burn-note, flight-track; this one was
  missed because it lives in the gapfix file, not the registrar
  files slice 59 swept). The one registrar test that DOES assert
  identity legitimately (`test_deadthings_games.py:1118`, invented
  challenge) still passes untouched: that registrar deliberately
  re-fetches and returns the live row — its own promise, not
  `ensure_job`'s.

**Fix (test-side):** `assert second is first` → id equality +
`first["status"] == "created"` / `second["status"] == "unchanged"`
+ same spec (`"every 5m"`) + one stored job + `add_calls == 1`,
with the contract comment. The idempotence property the test was
written to prove — same spec, same id, one row, no duplicate driver
— is kept in full; only the false identity shape is dropped.

After: **`tests/test_gapfix_unified_scheduler.py` 10 passed**
(was 8 passed / 2 failed).

## 2. Tick-tool fallback — the stack was built, the handlers were not

Baseline (pristine base, alone): **1 failed**
(`assert result["fired"] == 1`, got 0, at
`tests/test_gapfix_unified_scheduler.py:277`).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s61/tmp ~/.venv-s10/bin/python -m pytest tests/test_gapfix_unified_scheduler.py::test_tick_tool_builds_stack_from_home_when_boot_never_ran -p no:cacheprovider`

Root cause, traced with a probe
(`~/workspace/cap-sweep-scratch/s61/probe_tick_fallback.py`,
log `logs/probe_tick_fallback.log`):

- The home resolution is fine and the stack IS built: the fresh
  stack reads `<home>/autonomy/unified_queue.json`, sees the mission
  (`pending`, due), and the tick runs (`ok: True`).
- The tick does not fire because the fresh stack has **zero
  handlers**: `fresh.scheduler.handler_names() == []`,
  `missing_handlers() == {'mission-…': ['echo']}`, and the tick
  result is `{'fired': 0, 'deferred': 1, 'failed': 0}` with reason
  `"no handler registered for 'echo' — left pending, not done"`.
  That is `UnifiedScheduler._run_mission`
  (`nomorals/autonomy/unified.py:368-406`): a handler-less mission
  is deliberately left pending, never marked done.
- Handlers are in-memory callables registered on the boot-built
  stack only. In production the only mission handler is
  `notify_owner`, registered by `register_boot_autonomy`
  (`nomorals/autonomy/missions.py`) at boot
  (`nomorals/agents/partner/runtime.py:5318`). The tick tool's
  fallback (`nomorals/tools/autonomy.py:2046-2072`) called
  `build_stack(home)` and nothing else — so the fallback stack
  could never fire ANY mission, production ones included. The test
  only made it visible with a synthetic `"echo"` handler: even a
  correct fallback can never have a test-only handler, so the test
  as written could never pass without a production change.
- The tool's own comment said "the mission queue and the why log
  are files, so a fresh stack sees the same durable state" — true
  for the queue, false as a firing guarantee. The queue file alone
  is not enough.

**Fix (production, two parts):**

1. `nomorals/autonomy/missions.py` — new `register_mission_handlers
   (stack, notify_fn)` (exported in `__all__`), the handler
   registration factored out of `register_boot_autonomy`, which now
   calls it (boot path behaviour unchanged). Docstring states why
   organ ticks are NOT part of it: they are time-based, and
   re-arming them on a stack rebuilt every tick would fire them on
   every tick.
2. `nomorals/tools/autonomy.py` — the tick-tool fallback now calls
   `register_mission_handlers(stack, Notifier(_context).publish)`
   right after `build_stack(home)`. `Notifier(_context)` is the
   established pattern in the same file (lines 386, 599, …); with
   no gateway it is persist-only and `publish` never raises, so the
   tool's never-raises contract holds. The stale comment was
   corrected to name the handler gap.

Proven before the fix (`probe_tick_notify.py`,
`logs/probe_tick_notify.log`): a fresh stack + `notify_owner`
registered with `Notifier(ctx).publish` fires a production-shaped
mission — `fired: 1, deferred: 0, failed: 0`, mission `done`.
`Notifier(ctx)` constructs fine on the bare test context
(gateway `None`).

**Fix (test-side, matching):**
`test_tick_tool_builds_stack_from_home_when_boot_never_ran` now
schedules a production-shaped `notify_owner` nudge mission
(`NOTIFY_HANDLER_NAME`, the only handler production ever
schedules) instead of the synthetic `"echo"` mission, and
additionally asserts the firing was explained into the why store
(`why_last()["found"] is True`, mission id in `what_fired`), like
its sibling test does. The producer registers no handler at all
now — that is the point being proven: the handler comes from the
tick side's fresh stack.

**Neighbour caught by the fix (deliberate behaviour change):**
`test_gapfix_unified_missions.py::test_tick_tool_fresh_stack_skips_
missing_handler_honestly` failed after the production fix
(`assert 'done' != 'done'`): it produced a commitment mission —
handler `notify_owner` — and asserted the fresh stack leaves it
un-fired, which was the OLD fallback behaviour. The property it
guards (a mission with NO handler stays pending, never
done-skipped) is real, so the test was retargeted at a handler no
stack ever registers (`"never_registered"`), with stronger
assertions (`fired == 0`, `deferred == 1`, status `pending`,
the deferred result naming the missing handler). The old scenario
(a `notify_owner` mission un-fired on the fallback stack) no
longer exists through the tick tool. Verified: this test passed on
the pristine base and fails only after the production change.

## Test numbers (baseline → after, pristine base e9efe01)

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s61/tmp`. Counts from
`--junitxml` (this pytest prints no summary line under `-q`).

| Run | Collected | Baseline (e9efe01) | After fix |
|---|---|---|---|
| `test_gapfix_unified_scheduler.py` | 10 | 8 passed / 2 failed | **10 passed, exit 0** |
| `test_gapfix_unified_scheduler.py` + `test_gapfix_unified_missions.py` | 24 | — | **24 passed, exit 0** |
| Neighbours: unified-scheduler set (gapfix scheduler, gapfix missions, autonomy_unified_failures, scheduler_facade_parity, scheduler_root_round, scheduler_registrars) | 101 | — | **99 passed / 2 failed**, exit 1 (both failures pre-existing, see below) |
| Neighbours: slice-59 registrar set (8 files: group_games, organs_wiring, scheduler_registrars, deadthings_games, gapfix_share, memory_burn_notes, travel_tracking, games_stores_home) | 339 | (not run on pristine — no registrar code touched by this slice; slice 59 recorded 339 passed on its fixed base) | **339 passed, 0 failed, exit 0** |

Per-file neighbour totals: gapfix_unified_scheduler 10,
gapfix_unified_missions 14, autonomy_unified_failures 7,
scheduler_facade_parity 12, scheduler_root_round 24,
scheduler_registrars 34.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s61/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s61/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s61/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log)
```

Honest result: **exit 0**. `scipy` imports cleanly under the
rebuilt venv — no voice-module registration failures, so the slice
59 scipy gap stays fixed. The doctor warns no LLM provider is
configured (scripted mock provider) and the same unprovisioned
engines as prior slices (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb — all "provisions on demand" /
probe-only, not boot failures). **"Devon: ready" does NOT appear
— `doctor` does not print that line, so it is not claimed.**

## Leftovers

- **`tests/test_autonomy_unified_failures.py` has 2 pre-existing
  failures on the pristine base**, verified by running them in a
  clean-checkout worktree at `e9efe01` (both fail identically
  there, log `logs/pristine_neighbour_check.log`):
  `test_122_cleanup_failure_never_masks_write_error`
  (`len(debris) == 0`, expected 1 — the stranded temp file is not
  stranded) and `test_130_dir_fsync_failure_leaves_payload_intact`
  (`OSError: no dir fsync on this filesystem` propagates out of
  `atomic_write_json` instead of being best-effort). Both are in
  `atomic_write_json` (`nomorals/autonomy/unified.py`), which this
  slice did not touch, and neither is one of the two assigned
  failures — out of scope here, next slice's problem. The pristine
  worktree was removed after the check.
- The tick-tool fallback still does NOT re-register boot's organ
  ticks (wal-checkpoint, commitment-producer) — deliberate, see
  `register_mission_handlers`' docstring: re-arming them on a
  stack rebuilt every tick would fire them every tick. A fallback
  stack therefore fires missions already in the queue but does not
  produce new commitment nudges until boot runs. If that ever needs
  to change, the fallback would have to cache its stack into
  `context.extras["autonomy_stack"]` so ticks advance normally —
  a behaviour change, not done here.
- Live verification still owed on the user's box (unchanged from
  prior slices): a real due commitment nudge firing through the
  5m tick on a runtime where boot never built the stack, and the
  owner actually receiving the `notify_owner` page.
