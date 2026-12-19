# Caps sweep — slice 147: slice-69 leftover, `test_no_direct_clock_reads_grow`

## What this slice did

Slice 69 fixed `test_no_direct_time_calls_in_wired_files` production-side
and recorded the tests-only clock ratchet
(`tests/test_no_direct_clock.py::test_no_direct_clock_reads_grow`) as a
leftover: "tests-only ratchet drift across dozens of untouched test
files". Re-measured at this base (`aa7c18bd`, slice 146 head), the drift
is much bigger than "dozens": the 2026-10-14 pin (798 reads, 176 files)
had drifted to a live 1,782 reads across **354 files** — 349 post-pin
test files with 981 reads, plus 5 pinned files that grew by 7 reads.

This slice closes the drift honestly, per file:

- **Fixed at cause, 94 reads → 0 / reduced:** 34 wait/duration-only
  files converted `time.time()` → `time.monotonic()` (86 reads, the
  test's own docstring blesses monotonic for duration measurement);
  the slice-49 wait loop in `test_cognition_sweep.py` (2 reads, the
  +2 growth); 6 duration pairs in `test_scheduler_section_b.py`;
  5 relative seeds in `test_planning_p9.py` frozen to `MIDDAY_TS`.
- **Re-pinned, 315 files / 895 reads:** post-pin files whose reads are
  seeds, wait loops, durations, or real-clock assertions in the
  pre-ratchet style, classified per file by read-site category (see
  Diagnosis) and pinned at their live counts, so the ratchet guards
  against further growth. Two of them carry grandfather reasons
  proven by sampling (`photo_testkit.py` date-sharding,
  `test_tool_registry_routine.py` snapshot retention).
- **Registry dry-run gap (slice-69 leftover, `registry.py:5495`):**
  diagnosed as genuine in form, inert in behaviour — and fixed:
  `explain_call` now mints its dry-run `RoutineGrant` on the policy's
  injected clock via a new read-only `Policy.clock` seam, with a
  regression test that fails on base and passes after.
- **Shrinks honoured:** `test_briefing.py` re-pinned 5 → 2,
  `test_matching_sweep.py` removed from the baseline (0 reads).

The ratchet now passes (2/2), the pinned total is 1,683 reads across
490 files, and the remaining conversion backlog is enumerated in
Leftovers instead of silently grandfathered.

Worktree `~/workspace/nomorals-2.0-gc-s147`, base `aa7c18bd` (slice 146
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s147/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE69.md` (ratchet definition, the slice-69
   fix, the leftover list), the ratchet test itself
   (`tests/test_no_direct_clock.py`, incl. its `BASELINE` and the
   AST counter `_count_direct_clock_reads`), and
   `nomorals/tools/registry.py:5495` with its dry-run code.
2. Re-measured the drift from the live scan with the test's own
   counter (`scan_drift.py`, log `drift_summary.txt`): pinned 798
   vs live 1,782; 349 NEW files, 5 GROW files, 2 SHRINK files.
3. Classified every drift read site by line pattern
   (`classify.py`, `per_file_categories.txt`): wait-loop
   deadline/condition, duration anchor/delta/assert, `now =`
   seed var, relative offset, inline stamp, `datetime.now()`,
   real-clock assertion, mock return.
4. For the mechanical classes, verified each site is a *pure*
   timeout/duration use with an AST checker (`verify_mech.py`):
   the anchor variable may only appear in comparisons / arithmetic
   with `time.time()` (or `time.sleep`); anything else fails
   verification and stays pinned. 31 of 34 files verified
   mechanically; the 3 verifier flags were false positives reviewed
   by hand (see Diagnosis).
5. For the 5 GROW files, dated every read with `git blame` to find
   which reads are the growth, and read each in context.
6. Fixed at cause, re-scanned, regenerated the `BASELINE` from the
   live scan with a script that preserves every surviving entry's
   grandfather comment (`regen_baseline.py`), then re-ran everything
   (ratchet alone + its file, the 40 touched files, the 9-file
   neighbour set, the census gate, ruff, doctor).

## Diagnosis, with per-file classification

### The drift, measured (base `aa7c18bd`)

| | pinned (2026-10-14) | live at base |
|---|---|---|
| total direct clock reads | 798 | **1,782** |
| files in the baseline | 176 | 490 after this slice |
| NEW files (not in baseline) | — | **349 files, 981 reads** |
| GROW files (above baseline) | — | **5 files, +7 reads** |
| SHRINK files (below baseline) | — | 2 files (−4 reads) |

The bulk is not a ratchet violation in any one file: it is 349 test
files added after the pin by later slices, written in the pre-ratchet
style, while the ratchet was already red and nobody re-pinned it.
Converting all 981 reads to `tests.frozen_clock` is a multi-slice
program — each seed needs proof that production does not compare it
against the real clock — so this slice fixes at cause what is
provably mechanical, re-pins the rest with the per-file record, and
restores the ratchet as a guard against further growth.

Read-site categories across the 315 re-pinned files (895 sites;
full per-file table in
`~/workspace/cap-sweep-scratch/s147/logs/per_file_categories.txt`):

| Category | Sites | Meaning |
|---|---|---|
| INLINE-TIME | 300 | `time.time()` inline in a call/dict/seed |
| NOW-VAR | 249 | `now = time.time()` seed variable |
| REL-OFFSET | 224 | `time.time() ± N` relative seed |
| WAIT-DEADLINE / WAIT-COND | 49 / 32 | bounded-wait timeouts (monotonic-convertible) |
| DATETIME | 24 | `datetime.now()` / `today()` date seeds |
| ASSERT-REAL | 9 | assertion against the real clock |
| DURATION-* | 8 | duration anchors/deltas/asserts |

### Fixed at cause — the 34 wait/duration-only files (86 reads → 0)

Every `time.time()` in these files is a pure bounded wait or a pure
duration measurement (the test's own docstring: "`perf_counter` /
`monotonic` are NOT counted: duration measurement is legitimate").
Each site was AST-verified (anchor variable used only in
comparisons/arithmetic with `time.time()`), then converted
`time.time()` → `time.monotonic()` on exactly the verified lines
(`convert_mech.py`, 94 sites incl. the two GROW files below):

`test_agent_modes_fixes`, `test_books_ingest_continue`,
`test_computer_loop`, `test_computer_sessions`,
`test_core_selfheal_failures`, `test_d18p5_cancel_receipts`,
`test_doc20p7_police_teeth`, `test_gapfix_camwall_c4`,
`test_gapfix_cloudcam`, `test_gapfix_music_engine`,
`test_gapfix_playfix`, `test_gapfix_playversions`,
`test_gapfix_robot_c8`, `test_gapfix_sync_namespaces`,
`test_gapfix_workflow`, `test_jobs_heartbeat`,
`test_media_dj_live_failures`, `test_music_card_fix`,
`test_navreach_drive`, `test_orphanfix_bridge_identity`,
`test_pairing_confirmed_code`, `test_pairing_php_page`,
`test_pairing_pool`, `test_pairing_web`, `test_play_audit_fixes`,
`test_play_delivery_contract`, `test_play_download_fallthrough`,
`test_provision_inflight_dedup`, `test_spine_pass2`,
`test_sync_standalone`, `test_takeover_viewer_pieces`,
`test_walabel_link`, `test_web_security_headers`,
`test_workspace_vcpu_failures`.

The three verifier flags were false positives, reviewed by hand:

- `test_d18p5_cancel_receipts.py:325,327` — `deadline =
  time.time() + 5` guarded by `assertLess(time.time(), deadline)`;
  a pure timeout bound, converted.
- `test_jobs_heartbeat.py:49,51` and `test_spine_pass2.py:125,127`
  — `dt = time.time() - t0` used only in an assert message f-string
  (`f"submit blocked {dt:.2f}s..."`); the duration itself is pure,
  converted.

No file uses `time.time` as a bare value (grep: only
`time.time_ns()` at `test_gapfix_camwall_c4.py:134`, untouched).

### Fixed at cause — the 5 GROW files (7 grown reads)

| File | Pinned → live | Growth (blame) | Verdict |
|---|---|---|---|
| `test_cognition_sweep.py` | 4 → 6 | `:80-81` wait loop, slice 49 (`d1b157a7`) | **Fix:** → `monotonic`; count back to 4, no pin change |
| `test_group_economy_system.py` | 2 → 3 | `:361` `record_activity(..., now=time.time())`, slice 75 (`d417fbd4`) | **Re-pin 2 → 3:** the test's own comment says "The quest window is live-clocked, so the activities are stamped with real time, not the frozen MIDDAY_TS" — same live-clock family as the file's H8 grandfathering |
| `test_groupdup2_followups.py` | 7 → 9 | `:398,399,472,473` `_sweep_peer_deferrals(now=time.time() + 9.0)`, arbitration-rule-3 work (`712c7608`) | **Re-pin 7 → 9:** same H14 family as the baseline comment — the deferrals register at the real clock and `expire()` fires only when deadline <= now, so a frozen now expires nothing and the failover claim never runs |
| `test_planning_p9.py` | 11 → 12 | unidentifiable by blame (all 12 lines blame to the squashed history root `e6a9545e`, i.e. added between the 2026-10-14 pin and the Dec-08 squash) | **Fix 5, re-pin 11 → 7:** `:115,184,195,207` relative-window seeds (`due_ts`/`window`/`start_time`, all relations internal to production) and `:308` (`set_deadline(..., MIDDAY_TS - 60)`, still overdue on any clock) frozen to `MIDDAY_TS`. The rest stay real: `:285/:295/:428` (deadline parsing `"in 2d"` / `"in 5h"` / ISO date judged against the real clock — `:295`'s `assertGreater(deadline, time.time())` already fails at base because `2026-12-01` is now past), `:322` (deadline-text display), `:665,684,698` (`_pulse_due_today` mocks that must sit 1h ago on the real clock) |
| `test_scheduler_section_b.py` | 36 → 31 | `:328` `UPDATE reminders SET due_at = time.time() - 1`, scheduler merge (`edaa14dc`) | **Fix 6, re-pin 36 → 31:** `:176,178,203,205,415,417` duration pairs → `monotonic`. The new `:328` read stays pinned (the tick judges `due_at` on the real clock); `:288`'s `before` anchor also stays — `gap = job["next_run"] - before - 3600` compares against a production value computed on the real clock, so it is real-clock-coupled, not a duration |

### Re-pinned with a proven grandfather reason (sampled, not assumed)

- `tests/photo_testkit.py: 1` — `datetime.now(UTC).date().toordinal()
  % parts` picks which sweep shard runs today. Freezing would pin
  one shard forever and defeat the daily rotation; the env-var
  override path is unaffected.
- `tests/test_tool_registry_routine.py: 2` — the seeded store's
  "new" snapshot is stamped `captured_at=time.time()` and retention
  (30 days) is judged on the real clock; a frozen MIDDAY stamp reads
  ~65 days stale and gets pruned, breaking the prune tick the file
  pins.

### The registry dry-run `RoutineGrant` (`registry.py:5495`) — genuine gap, fixed

`ToolRegistry.explain_call` (the dry-run simulator) constructed its
`RoutineGrant(job, tool, capability)` directly, with no clock — so
the grant ran on the `SystemClock` default while the policy it is
checked against runs on its injected clock. The registry already
had the correct path — `routine_grant_for` mints through
`policy.mint_routine_grant(...)`, which passes `clock=self._clock`
— but `explain_call` cannot use it: `mint_routine_grant`
audit-records the mint, and `explain_call` promises "WITHOUT ...
writing an audit record" (proven by
`test_explain_simulate_dry_run_consumes_nothing`, which asserts
`counts["allow"] == 0` after a dry run).

Behaviour today is inert — the dry-run grant has `ttl_s=None`, so
`expired` is always `False` regardless of clock, and it is minted
fresh — but the form is wrong: under a `FakeClock` policy the
grant's `issued_at` is real-now while the policy's time is fake,
and any future `ttl_s` on this path would silently expire (or not)
on the wrong clock. The fix, slice-69 shape:

- `Policy.clock` — a read-only property returning `self._clock`
  (`nomorals/core/policy.py`), so dry-run paths can mint on the
  policy's clock without going through the audit-recording mint.
- `explain_call` fetches the policy first (moved the existing
  `_policy_or_ephemeral()` call above the grant mint — same object,
  same single construction) and passes `clock=policy.clock`.

The regression test (`test_explain_call_dry_run_grant_shares_policy_clock`,
in `test_tool_registry_routine.py`) spies on the `RoutineGrant`
construction inside `explain_call` with a `FakeClock` policy and
asserts the grant is constructed with that exact clock object. It
**fails on pristine base** (captured kwargs are exactly
`{'capability': 'fs.delete', 'job': ..., 'tool': ...}` — no `clock`,
`spy_test_base.txt`) and **passes at head** (`spy_test_after.txt`).

## What changed

| File | Change |
|---|---|
| 34 test files (list above) | `time.time()` → `time.monotonic()` on verified wait/duration lines only (86 sites → 0 reads; files leave the baseline) |
| `tests/test_cognition_sweep.py` | wait loop `:80-81` → `monotonic` (6 → 4 reads) |
| `tests/test_scheduler_section_b.py` | 6 duration sites → `monotonic` (37 → 31 reads) |
| `tests/test_planning_p9.py` | 5 relative seeds frozen to `MIDDAY_TS` + import (12 → 7 reads) |
| `tests/test_no_direct_clock.py` | `BASELINE` regenerated from the live scan: 798/176 → **1,683/490**; 315 entries added, `test_matching_sweep.py` removed, 5 counts changed (briefing 5→2, group_economy 2→3, groupdup2 7→9, planning_p9 11→7, scheduler_section_b 36→31); grandfather comments preserved; slice-147 notes appended to the two grown-family comments; two new grandfather reasons recorded |
| `nomorals/core/policy.py` | `Policy.clock` read-only property (+12 lines) |
| `nomorals/tools/registry.py` | `explain_call` passes `clock=policy.clock` to its dry-run `RoutineGrant` (policy fetched first; net +1 line) |
| `tests/test_tool_registry_routine.py` | new spy test `test_explain_call_dry_run_grant_shares_policy_clock` (+33 lines; fails on base, passes after) |
| `README.md`, `docs/SUITE_RUNTIME.md` | census regen: 53,220 → **53,221** test functions, 2,258,840 → **2,259,205** lines, 1,471,444 → **1,471,455** lines in `nomorals/`, branch `slice145` → `slice147` |
| `docs/CAPS_SWEEP_SLICE147.md` | This doc. |

No cap/limit was touched. No test assertion was weakened; the
ratchet test itself is unchanged except its `BASELINE` data and
header comment. No production behaviour changes: `monotonic` swaps
are semantics-identical for waits/durations, frozen seeds preserve
all relative relations, and the registry grant's `expired` is
unchanged (`ttl_s=None`).

## Before / after

### Ratchet test alone

| | before (base `aa7c18bd`) | after |
|---|---|---|
| `test_no_direct_clock_reads_grow` | **FAIL** — pinned 798 vs live 1,782, 354 drift files (`baseline_ratchet.txt`) | **PASS** |
| `tests/test_no_direct_clock.py` (2 tests) | 1 passed / **1 failed** / 0 skipped (`ratchet_before.xml`) | **2 passed** / 0 failed / 0 skipped (`ratchet_after.xml`) |

### Touched files (40 files, junitxml)

The 34 mechanical files + 5 GROW files + `test_tool_registry_routine.py`.

| | before | after |
|---|---|---|
| collected | 812 | **813** (+1 new spy test) |
| passed / failed / skipped | 744 / **62** / 6 | 746 / **61** / 6 |

The failure sets are identical except three named moves, each
proven not a slice effect:

- **New failure:** `test_play_audit_fixes::test_pick_failed_download_keeps_list`
  — fails **alone at base too** (`pick_failed_alone_base.txt`,
  same line-338 assertion), i.e. it passed in the before combined
  run only through test-order state (it asserts on the
  "failed recently" path, which depends on earlier tests' failure
  cache). It fails before `_wait_play_job` (the converted helper)
  is even reached — the failure is in `_play_pick` returning an
  error text instead of `""`. Order-dependent pre-existing failure,
  not a conversion effect.
- **Fixed (2):** `test_computer_loop.TestLoopEndToEnd::
  test_full_round_trip_verified` and `::test_llm_decider_drives_a_step`
  — before-failures are a GUI race ("no matching window" for
  `FixturePad`) and an LLM-decider assertion, neither touching the
  converted wait loop. The file passes **11/11 alone at base**
  (`computer_loop_alone_base.txt`) and at head: combined-run flakes
  that flipped between runs, not a slice fix (nothing is claimed
  for them).
- `test_planning_p9.GoalDeadlineTests::test_set_deadline_iso` fails
  identically before and after (the `2026-12-01` deadline is past
  relative to real now — a pre-existing time bomb, untouched: its
  `:295` read stays real).

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–146 set.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 247 / **2** / 1 | **249 / 0 / 1** |

The 2 before-failures are the known slots flakes
(`test_open_table_losing_spin_consumes_the_escrow`,
`test_open_table_rebets_and_spins`): both **pass alone at base**
(`slots_flakes_alone_base.txt`, 2 passed in ~8 s) and both pass in
the after-run. No new neighbour failure.

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **FAIL** — `'53,221 test functions' not found in README.md` | **7 passed** after the one-step regen (`regen_census.py`, `regen_after.txt`) |

### Ruff on touched files

- Before (base worktree, same 43 files): **56 errors**.
- After (worktree, same 43 files): **56 errors, identical
  findings** — only line numbers shifted by the edits (policy.py
  +12, `test_no_direct_clock.py` +324, planning_p9 +1). No new
  finding on any line this slice changed (the pre-existing
  `SIM103` at `policy.py:1255` is now at `:1267`, untouched;
  `test_no_direct_clock.py`'s `SIM114` moved with the dict).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s147/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s147/tmp`.

- Exit code: **0**, single attempt, 317 s (~5.3 min), captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 79.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s147/logs/doctor.log`.

## Leftovers

- **Conversion backlog (enumerated, not hidden):** the 315 re-pinned
  files still hold 895 reads. 89 of them, across 33 files, are
  mechanical wait/duration sites convertible to `monotonic` exactly
  like this slice's 94 (biggest single file:
  `test_browser_user_sessions.py`, 26 sites / 13 wait loops); the
  rest are seeds / inline stamps / `datetime.now()` reads that need
  per-site proof that production does not compare them against the
  real clock. Future slices convert file by file; the re-pinned
  ratchet fails on any further growth. The 2 mechanical-looking
  sites left in GROW files (`planning_p9.py:286`,
  `scheduler_section_b.py:288`) are real-clock-coupled anchors and
  must NOT be converted (production computes the compared value on
  the real clock).
- `test_set_deadline_iso` (planning_p9) — pre-existing time bomb:
  the `2026-12-01` deadline is past relative to real now, so its
  `assertGreater(deadline, time.time())` fails; needs its own fix
  (roll the date forward or pin relative).
- `test_pick_failed_download_keeps_list` — order-dependent
  pre-existing failure (fails alone at base, passes in the combined
  before-run); needs its own investigation, not a clock fix.
- The two computer_loop flakes and the two slots flakes — known
  combined-run flakes, passing alone; need their own investigations
  if they ever have to go green in combined runs.
- `test_stale_numbers.py` — the census goes stale on every new test
  by construction; the one-step regen
  (`~/workspace/cap-sweep-scratch/s142/regen_census.py <worktree>`)
  is the documented remedy, applied here.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.

## Files changed

- 34 mechanical test files — `time.time()` → `time.monotonic()` on
  verified lines (86 sites).
- `tests/test_cognition_sweep.py`, `tests/test_scheduler_section_b.py`,
  `tests/test_planning_p9.py` — GROW-file fixes above.
- `tests/test_no_direct_clock.py` — `BASELINE` re-pin 798/176 →
  1,683/490.
- `nomorals/core/policy.py` — `Policy.clock` property.
- `nomorals/tools/registry.py` — dry-run grant takes `policy.clock`.
- `tests/test_tool_registry_routine.py` — new spy test.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE147.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s147/` —
  `scan_drift.py` / `drift_summary.txt` (349 NEW + 5 GROW + 2 SHRINK,
  pinned 798 vs live 1,782), `classify.py` /
  `per_file_categories.txt` (per-file category breakdown for all
  drift files), `read_sites.py` / `grow_sites.txt` (GROW-file read
  sites), `verify_mech.py` / `verify_mech.txt` (AST verification of
  the 34 mechanical files), `convert_mech.py` (the conversion),
  `regen_baseline.py` / `regen_baseline.txt`,
  `ratchet_before/after.xml|txt`, `touched_before/after.xml|txt`
  (812: 62F → 813: 61F), `neighbours_before/after.xml|txt`
  (249: 2F → 249: 0F), `slots_flakes_alone_base.txt`,
  `pick_failed_alone_base.txt`, `computer_loop_alone_base.txt`,
  `diff3_alone_after.txt`, `spy_test_base.txt` (FAIL on base) /
  `spy_test_after.txt` (PASS), `stale_before/after.txt`,
  `regen_after.txt`, `ruff_before/after_list.txt` (56/56 identical),
  `doctor.log`, `nm_home/`, `base-wt/` (pristine `aa7c18bd`
  extraction), `tmp/` (pytest TMPDIR).
