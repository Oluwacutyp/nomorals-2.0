# Caps sweep — slice 149: slice-148 leftover, the 62 original-baseline clock sites

## What this slice did

Slice 148 converted its 113-site backlog and recorded the leftover:
"re-derivation found 151 mechanical-looking sites across 70 files, not
89/33 — the extra 62 sit in 35 files of the original 2026-10-14
baseline slice 147 never classified; many sit under detailed
grandfather comments and may be real-clock-coupled. They need the same
per-site verification in a later slice." This slice does that
verification, re-derived from the live scan at this base, not taken
from memory:

- **Re-derived, and corrected:** the 35 original-baseline files hold
  **60** regex-mechanical sites, not 62. Slice 148's "62" counted the
  2 forbidden anchors as well — `planning_p9.py:286` and
  `scheduler_section_b.py:288` sit in 2 *other* files, so the
  151-site total decomposes as 89 (33 drift-scope files) + 60 (35
  original files) + 2 (forbidden anchors) across 70 files, and the
  live scan at this base reads **67** mechanical sites across 41
  files: 60 + the 5 slice-148 verification failures + the 2 forbidden
  anchors.
- **Converted, 66 sites → `time.monotonic()` in 22 files:** every
  `time.time()` read that AST verification + hand review proves is
  used ONLY for a wait/duration (elapsed-time) computation, never
  compared against a real-clock value. The count is 66, not 60: 36 of
  the 60 regex-mechanical sites pass verification, 28 wait-condition
  companions / mis-filed anchors convert with them (the same shape as
  slice 148's +29), and 2 more are a hand-verified override of a
  verifier false positive (the `comfy_backend` span pair — see
  Diagnosis).
- **Left pinned, 22 sites in 15 files:** the regex-mechanical sites
  that fail verification — `now=`/`at=` seeds passed to production,
  anchors compared against values production minted on the real
  clock, and the two grandfather-commented sites (`mongo_p5` H13,
  `parity14` H12). Those 15 files convert 0 sites from this group
  (2 of them, `missions_g3` and `wave_e_gaps`, still convert their
  wait loops) and keep their pinned counts, less any wait-loop
  conversion.
- **The 2 forbidden anchors untouched:** `planning_p9.py:286` and
  `scheduler_section_b.py:288` were never converted, and their files'
  counts are unchanged (7 and 31). The 5 sites slice 148 left pinned
  (`test_gapfix_own_domain_mail.py:106`, `test_gapfix_rose3.py:275`,
  `test_sched_stuck.py:123`, both `t0` sites in
  `test_pass_m2_realtalk.py`) were never re-opened and are unchanged.
- **Re-pinned:** the ratchet `BASELINE` regenerated from the live
  scan — **1,570 reads / 478 files → 1,504 reads / 470 files**; 8
  files read 0 now and leave the baseline, 14 shrink, 0 grow.

The ratchet passes (2/2) at head. No cap/limit was touched. No test
assertion was weakened; the ratchet test itself is unchanged except
its `BASELINE` data and header comment. No production behaviour
changes: `monotonic` swaps are semantics-identical for waits/durations.

Worktree `~/workspace/nomorals-2.0-gc-s149`, base `e70710d0` (slice 148
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s149/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE148.md` (re-derivation method,
   classifier, per-site log, the 62-site list) and
   `docs/CAPS_SWEEP_SLICE147.md` (conversion method, the forbidden
   anchors, the grandfather reasons), the ratchet test
   (`tests/test_no_direct_clock.py`, incl. its `BASELINE` and the AST
   counter `_count_direct_clock_reads`), and slice 148's scratch
   (`list_backlog.py`, `verify_s148.py`, `convert_s148.py`,
   `regen_baseline.py`).
2. Re-ran the live scan with the test's own counter at base
   (`list_backlog.py`, `logs/backlog.txt`): pinned 1,570 / 478 ==
   live 1,570 / 478, zero mismatches — the base is exactly the
   slice-148 pin. Site categories over all live reads: REL-OFFSET
   513, NOW-VAR 461, INLINE-TIME 440, DATETIME 41, ASSERT-REAL 41,
   DURATION-ANCHOR 26, WAIT-DEADLINE 25, WAIT-COND 12, MOCK-RETURN 7,
   ASSERT-DURATION 2, DURATION-DELTA 2. Mechanical backlog: 67 sites
   across 41 files (60 in the 35 scope files + 5 slice-148 failures
   + 2 forbidden anchors).
3. Listed every clock-read line in the 35 scope files
   (`logs/scope_sites.txt`, 205 lines) and verified each site with
   the slice-148 per-site AST checker adapted to this scope
   (`verify_s149.py`, `logs/verify_s149.txt`): an anchor is
   `X = time.time()` or `X = time.time() + N`; it passes iff every
   Load use of that assignment instance sits inside a Compare/BinOp
   that also contains a `time.time()` call (or a `time.sleep` arg); a
   `time.time()` call converts iff it is a passing anchor's
   assignment or sits in a pure-time expression with a passing
   anchor. Verdict: **CONVERT 64 / LEAVE 138** (202 lines — 3 scope
   lines carry two calls on one line, e.g. `scheduler_sweep:631`).
4. Read every one of the 24 regex-mechanical LEAVE sites in context,
   with the production code behind each comparison, and every
   CONVERT site's surrounding loop — including the two files whose
   `BASELINE` entries carry grandfather comments (`test_mongo_p5.py`
   H13, `test_parity14_tg_lifecycle.py` H12; the other 33 scope
   files have no grandfather comment). One verifier LEAVE pair was
   overturned by hand (see Diagnosis); the other 22 stay pinned.
5. Converted exactly the 66 lines (`convert_s149.py`, asserting one
   `time.time()` per line; the diff is 66 lines, all
   `time.time()` → `time.monotonic()`), regenerated the `BASELINE`
   from the live scan with the slice-148 script adapted to this slice
   (`regen_baseline.py`, `logs/regen_baseline.txt`, preserving every
   surviving entry's grandfather comment), then re-ran everything
   (ratchet alone + its file, the 35 touched files, the 9-file
   neighbour set, the census gate, ruff, doctor).

## Diagnosis, with per-site evidence

### The 62 → 60 correction

Slice 148's leftover says "the extra 62 sit in 35 files". The live
scan at both bases says the 35 files hold 60 regex-mechanical sites
(verified: the per-file counts in `s148/logs/backlog.txt` and
`s149/logs/backlog.txt` agree file by file for all 35). The missing
2 are the forbidden anchors: `planning_p9.py:286` and
`scheduler_section_b.py:288` are DURATION-ANCHOR sites in 2 files
outside the 35, and 89 + 60 + 2 = 151 across 33 + 35 + 2 = 70 files
— the s148 total. The "62" was the 60 plus the 2 forbidden anchors
counted in. Nothing else changes: the scope of this slice is still
exactly those 35 files.

### The 60 → 66 reconciliation

| | Sites |
|---|---|
| Regex-mechanical count (35 files) | 60 |
| − regex-mechanical anchors that fail verification (24) | −24 |
| + wait-condition companions filed as INLINE-TIME (16) | +16 |
| + anchor lines filed as NOW-VAR/REL-OFFSET (11) | +11 |
| + duration-assert companion filed as INLINE-TIME (1) | +1 |
| + hand-verified override, `comfy_backend` span pair (2) | +2 |
| **Converted** | **66** |

The 16 companions are part of the same wait loops as the 36 passing
mechanical sites and MUST convert with them — converting a
`deadline = time.time() + N` assignment but not its
`while time.time() < deadline` condition would mix clocks and break
the wait:

- Multi-name `while` heads (16): builders_sweep `:252,:271`,
  orchestration_p9 `:145`, phone_reliability `:93,:110`, r10 `:270`,
  social_adapters_deep `:366`, stream `:101`, stream_sweep `:645`,
  sync_sweep `:515,:521,:545`, triggers `:773`, wave_e_gaps
  `:126,:147,:167`.
- The 11 missed anchors are `end = time.time() + …` (concurrency_r9
  `:57`, missions_g3 `:123`, mqtt `:92`, stream_sweep
  `:139,:375,:552,:644`, workspace_sweep `:45` — the WAIT-DEADLINE
  regex only matches the literal name `deadline`), `stop_at =
  time.time() + duration` (audit_r23 `:405`), and `t = time.time()` /
  `t2 = time.time()` (books_sweep `:503,:508` — the DURATION-ANCHOR
  regex only matches `t0|start|before|t_start|t1`, so bare `t`
  filed as NOW-VAR).
- The 1 duration companion is books_sweep `:506`
  (`assertGreaterEqual(time.time() - t, 0.04)` — the ASSERT-DURATION
  regex only matches `assertLess|assertGreater`, not
  `assertGreaterEqual`, so it filed as INLINE-TIME; `:510` with
  `assertLess` was counted as mechanical).

### The one verifier override — `comfy_backend:91,95`

`start = time.time()` in the fake Comfy `/prompt` handler, then
`self.prompt_spans.append((start, time.time()))`. The verifier
flags both LEAVE (`start` used in a Tuple, not a Compare/BinOp).
Hand review overturns it: the only consumer of `prompt_spans` in
the file is `test_gpu_lock_serializes_concurrent_generations`
(`:290-293`), which asserts only `e1 <= s2 or e2 <= s1` — the two
spans' endpoints compared against each other, a pure
duration/ordering measurement. Both endpoints convert together, so
the ordering is preserved exactly, and no other code (test or
production) reads the spans. This is the slice-147 `dt`-in-f-string
shape: a pure use the AST checker cannot see through a container.

### Converted — per file (66 sites, 22 files)

Every site below was AST-verified (anchor + all its uses pure-time)
and the line text read. Files marked "leaves" read 0 after and drop
out of the baseline.

| File | Sites | Lines | Pinned before → after |
|---|---|---|---|
| `test_audit_r17.py` | 2 | 82, 83 (DB-poll `_wait_state`) | 4 → 2 (`:44` `now` + `:78` kv stamp remain) |
| `test_audit_r18.py` | 2 | 131, 132 (DB-poll `_wait_state`) | 6 → 4 (`:60,:207,:225,:244` `now` seeds remain) |
| `test_audit_r23.py` | 2 | 405, 409 (SSE read until duration elapses) | 4 → 2 (`:428,:438` `ts` seeds remain) |
| `test_books_sweep.py` | 4 | 503, 506, 508, 510 (Fetcher rate-limit durations) | 4 → 0, leaves |
| `test_builders_sweep.py` | 4 | 251, 252, 270, 271 (two 15 s restart waits) | 5 → 1 (`:420` `future` seed remains) |
| `test_comfy_backend.py` | 2 | 91, 95 (span pair, see override above) | 2 → 0, leaves |
| `test_concurrency_r9.py` | 2 | 57, 58 (`_wait` helper) | 2 → 0, leaves |
| `test_missions_g3.py` | 2 | 123, 124 (`_wait` helper) | 8 → 6 (`:68,:76,:170,:198,:207,:221` heartbeat stamps remain) |
| `test_mqtt.py` | 2 | 92, 93 (`_wait` helper) | 2 → 0, leaves |
| `test_orchestration_p9.py` | 2 | 144, 145 (link-firing wait) | 2 → 0, leaves |
| `test_os_sweep.py` | 2 | 150, 151 (health-check wait) | 9 → 7 (`:317,:322` activity stamps, `:558,:561,:563,:575,:577` journal `ts` remain) |
| `test_phone_reliability.py` | 4 | 92, 93, 109, 110 (two 10 s give-up waits) | 10 → 6 (`:150,:162,:212,:219,:229,:239` seeds/stamps remain) |
| `test_r10_startup_shutdown.py` | 2 | 269, 270 (SIGTERM-handler wait) | 8 → 6 (`:137,:161,:179,:191,:227,:236` stamps/seeds remain) |
| `test_shutdown_drain.py` | 4 | 124, 126, 141, 143 (drain elapsed, asserted `< 5.0` / `> 0.3`) | 5 → 1 (`:114` `done_at` stamp remains) |
| `test_snapshots.py` | 2 | 137, 138 (lock-holder wait) | 2 → 0, leaves |
| `test_social_adapters_deep.py` | 2 | 365, 366 (outbox-flush wait) | 4 → 2 (`:182` `now` + `:321` `ts` remain) |
| `test_stream.py` | 2 | 99, 101 (socket read until event/timeout) | 2 → 0, leaves |
| `test_stream_sweep.py` | 8 | 139, 140, 375, 376, 552, 553, 644, 645 (four drain/collect waits) | 10 → 2 (`:371` `since` + `:373` event stamp remain) |
| `test_sync_sweep.py` | 6 | 514, 515, 520, 521, 544, 545 (three 5 s autosync waits) | 11 → 5 (`:47,:203,:648,:649,:658` seeds/stamps remain) |
| `test_triggers.py` | 2 | 772, 773 (file-watch wait) | 5 → 3 (`:107,:112,:330` trigger seeds remain) |
| `test_wave_e_gaps.py` | 6 | 125, 126, 146, 147, 166, 167 (three semaphore-drain waits) | 7 → 1 (`:526` `before` remains) |
| `test_workspace_sweep.py` | 2 | 45, 46 (`wait_for` helper) | 2 → 0, leaves |

### Left pinned — the 22 verification failures (15 files, 0 converted from this group)

Each was read in context, with the production code behind the
comparison. All are the `scheduler_section_b.py:288` shape (the
anchor is subtracted from / compared against a value production
minted on the real clock) or a seed passed to production — so
`monotonic` would change the asserted outcome, not just the clock:

- `test_challenges.py:175,182,188,219` — `t0 = time.time()` passed
  as `now=t0` / `now=t0 + 86400` to production `checkin` /
  `at_risk` (streak day-boundary logic). A seed passed to
  production; out of scope.
- `test_console_sweep.py:401` — `before = time.time()`;
  `DebugHub.errors_since(before - 1)`, where the log-record
  timestamps `errors_since` compares against are minted on the real
  clock (`nomorals/console/debug.py:361-368`; `log_rate` at `:373`
  cuts off on `time.time()` too).
- `test_group_travel.py:90,94` — `deadline=time.time() - 1` /
  `+ 3600` passed to production `create_poll`; `is_closed()` judges
  the deadline against real now (same family as the H13 comment in
  `test_mongo_p5.py`). With a monotonic deadline `:94`'s
  `assert not p2.is_closed()` would fail — the deadline would read
  decades past.
- `test_health_sweep.py:470,483` — `t0 = time.time()` passed as
  `now=` seeds to production `checkin` (streak/freeze logic). A
  seed passed to production; out of scope.
- `test_missions_g3.py:221` — `assertLess(time.time() -
  hb.get("at", 0), 60.0)` where `hb["at"]` is written by
  production's `RealRunner` heartbeat on the real clock. The wait
  loop at `:123-124` in the same file converts; this line does not.
- `test_mongo_p5.py:6692` — `deadline=time.time() + 3600` for a trip
  poll. Pinned by the file's own H13 grandfather comment, quoted
  verbatim: "the trip poll deadline (1 read) is judged by
  is_closed() and polls_closing_soon() against real now". The
  comment is evidence, not a hurdle to override.
- `test_parity14_tg_lifecycle.py:599` — `before = time.time()`;
  `assert before + 7100 < landed < time.time() + 7300`. Pinned by
  the file's own H12 grandfather comment: "the composed '+2h' test
  asserts the parsed landing sits in a real-clock window —
  production parses relative offsets against the real clock
  (parse_schedule_args takes time.time() from the /sendlater
  handler), so a frozen 'before' would sit ~32 days before the real
  landing and the window would never hold."
- `test_planning_sweep.py:172,192` — `t0 = time.time()` passed to
  production `_solve_greedy(..., t0)` / `_two_opt(..., t0=t0)`.
  Production mints its own clock internally
  (`nomorals/planning/route.py:362,607,796` — `t0 = start_time if
  start_time is not None else time.time()`), so a monotonic seed
  would be compared against real-clock reads.
- `test_power_sweep.py:618,748` — `deadline=time.time() - 1` /
  `+ 600` passed to production `PowerAwareScheduler.dispatch`;
  `poll()` judges the deadline against real now (overdue →
  escalate; future → dispatchable).
- `test_proxylab_stream1.py:466` — `t0 = time.time()` passed as
  `at=t0` to production `record_failure`; `backoff_until` is judged
  against the real clock (`:530` asserts it greater than
  `time.time()`).
- `test_resources_full.py:239` — `t0 = time.time()` passed as
  `now=` to production `DegradationLadder.update` (calm-window
  logic compares against stored stamps). A seed passed to
  production; out of scope.
- `test_scheduler_sweep.py:354` — `before = time.time()`;
  `assert 19*60 <= rem.due_at - before <= 21*60`, where `due_at`
  is parsed by production from `"in 20 minutes"` on the real clock.
  The exact `scheduler_section_b.py:288` shape.
- `test_sync.py:69,72` — `t0`/`t1` used with
  `list_changed_since(t1)` / `list_changed_since(t0 - 1)`, while
  production's `put` mints `updated_at=time.time()` on the real
  clock (`nomorals/sync/store.py:283,299,362,399`; the module
  docstring calls `updated_at` "the human wall-clock display
  field"). A monotonic `t1` would make every stored record qualify.
- `test_travel_sweep.py:387` — `deadline=time.time() + 3600` for a
  trip poll; `polls_closing_soon` judges it against real now (H13
  family, same as `test_mongo_p5.py:6692`).
- `test_wave_e_gaps.py:526` — `before = time.time()`;
  `assertGreaterEqual(err["at"], before)` where `err["at"]` is
  stamped by production `record_plan_error` via `_now()`, and
  `_now()` is `time.time()`
  (`nomorals/storage/router_telemetry.py:87-88,133-140`). The three
  semaphore-drain waits in the same file convert; this line does
  not.

The other LEAVE lines in the 35 scope files are seeds / inline
stamps / relative offsets (INLINE-TIME / NOW-VAR / REL-OFFSET) —
the categories the task excludes; they stay pinned and are listed
per file in the conversion table above. The 13 files with zero
conversions from this group (`test_challenges.py`,
`test_console_sweep.py`, `test_group_travel.py`,
`test_health_sweep.py`, `test_mongo_p5.py`,
`test_parity14_tg_lifecycle.py`, `test_planning_sweep.py`,
`test_power_sweep.py`, `test_proxylab_stream1.py`,
`test_resources_full.py`, `test_scheduler_sweep.py`,
`test_sync.py`, `test_travel_sweep.py`) keep their pinned counts
unchanged.

### The 2 forbidden anchors — untouched

`planning_p9.py:286` (`before` anchor; `gap = job["next_run"] -
before - 3600` compares against a production value on the real
clock) and `scheduler_section_b.py:288` (same shape) were not in
the 35-file scope, were never converted, and their files' counts are
unchanged (7 and 31). The 5 sites slice 148 left pinned
(`test_gapfix_own_domain_mail.py:106`,
`test_gapfix_rose3.py:275`, `test_sched_stuck.py:123`, both `t0`
sites in `test_pass_m2_realtalk.py`) were never re-opened and are
unchanged.

## What changed

| File | Change |
|---|---|
| 22 test files (table above) | `time.time()` → `time.monotonic()` on verified wait/duration lines only (66 sites) |
| `tests/test_no_direct_clock.py` | `BASELINE` regenerated from the live scan: 1,570/478 → **1,504/470**; 8 entries removed (files at 0), 14 counts changed (table above); grandfather comments preserved (H12/H13 intact); header comment updated to slice 149 |
| `README.md`, `docs/SUITE_RUNTIME.md` | census regen: 2,259,193 → **2,259,185** non-blank non-comment lines (the 8 removed baseline entries), branch `slice148` → `slice149`; test-function count unchanged (53,221) |
| `docs/CAPS_SWEEP_SLICE149.md` | This doc. |

No test added, no test removed, no production file touched. No cap/limit
was touched. No test assertion was weakened.

## Before / after

### Ratchet test alone

| | before (base `e70710d0`) | after |
|---|---|---|
| `test_no_direct_clock_reads_grow` | **PASS** (pinned 1,570 / live 1,570, 478 files) | **PASS** |
| `tests/test_no_direct_clock.py` (2 tests) | **2 passed** / 0 failed / 0 skipped (`ratchet_before.xml`) | **2 passed** / 0 failed / 0 skipped (`ratchet_after.xml`) |

### Touched files (35 files, junitxml)

The 22 converted files + the 13 zero-conversion scope files (in the
before/after runs for completeness, unedited).

| | before | after |
|---|---|---|
| collected | 1708 | 1708 |
| passed / failed / skipped | 1231 / **3** / 474 | 1231 / **3** / 474 |

The failure sets are identical — same 3 names, all proven to fail
alone at pristine base too (`touched3_alone_base.txt`, run before
any edit) and none of them executing a converted wait loop:

- `test_audit_r23::DoctorRouterFixTest::
  test_doctor_rebuild_path_produces_working_router` — doctor
  rebuild path, not a clock wait.
- `test_mongo_p5::TestSidecarRegistry::
  test_no_unclassified_sidecar_modules` — sidecar module
  classification, not a clock wait.
- `test_phone_reliability::CorruptDbTests::
  test_corrupt_file_quarantined_and_fresh_boot` — corrupt-DB
  quarantine, not a clock wait.

No conversion-fixed flake and no new failure. The known leftovers
`test_set_deadline_iso`, `test_pick_failed_download_keeps_list` and
`test_orchestrator_rejects_phantom_success_path` did not occur in
either run.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–148 set.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 249 / **0** / 1 | **249 / 0 / 1** |

Identical. No neighbour failure either side (the slots flake seen
in slice 147/148 before-runs did not occur here).

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **FAIL** — `'2,259,185 non-blank' not found in README.md` | **7 passed** after the one-step regen (`regen_census.py`, `regen_census.txt`) |

Only the total-line count moved (2,259,193 → 2,259,185: the 8 removed
baseline entries are 8 non-blank non-comment code lines; the removed
grandfather comments don't count). Test functions, test files, total
files, `nomorals/` lines all unchanged.

### Ruff on touched files

- Before (base worktree, 35 scope files + `test_no_direct_clock.py`):
  **173 errors**.
- After (worktree, same 36 files): **173 errors, identical findings**
  — the only diff lines are the slice-148 → slice-149 header text in
  `test_no_direct_clock.py` and the resulting line-number shift of
  that file's pre-existing `SIM114` (849 → 847). No new finding on
  any line this slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s149/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s149/tmp`.

- Exit code: **0**, single attempt, 226 s (~3.8 min), captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 78.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s149/logs/doctor.log`.

## Leftovers

- **Conversion backlog (remaining):** 1,504 pinned reads across 470
  files. Of these, the 22 sites left pinned here (15 files, listed
  in Diagnosis) still need per-site proof that production does not
  compare them against the real clock — most are seeds passed to
  production or anchors compared against production real-clock
  values, so conversion would need a production seam (frozen-clock
  injection), not a `monotonic` swap. The rest are seeds / inline
  stamps / `datetime.now()` reads needing the same proof. Future
  slices convert file by file; the re-pinned ratchet fails on any
  further growth. The 2 forbidden anchors (`planning_p9.py:286`,
  `scheduler_section_b.py:288`) must NOT be converted, nor the 5
  sites slice 148 left pinned.
- The 3 pre-existing touched-file failures (audit_r23 doctor
  rebuild, mongo_p5 sidecar registry, phone_reliability corrupt-DB
  quarantine) — all fail alone at base, none touches a converted
  wait loop; each needs its own investigation, not a clock fix.
- `test_set_deadline_iso` (planning_p9) — pre-existing time bomb
  from slice 147 (the `2026-12-01` deadline is past relative to
  real now); untouched here, did not occur in this slice's runs.
- `test_pick_failed_download_keeps_list` and
  `test_orchestrator_rejects_phantom_success_path` —
  order-dependent pre-existing failures from slices 147/148;
  untouched here, did not occur in this slice's runs.
- `test_stale_numbers.py` — the census goes stale on every
  line-count change by construction; the one-step regen
  (`~/workspace/cap-sweep-scratch/s142/regen_census.py <worktree>`,
  print-only — paste the printed lines into README.md and
  `docs/SUITE_RUNTIME.md`) is the documented remedy, applied here.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.

## Files changed

- 22 test files — `time.time()` → `time.monotonic()` on verified
  lines (66 sites).
- `tests/test_no_direct_clock.py` — `BASELINE` re-pin 1,570/478 →
  1,504/470.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE149.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s149/` —
  `list_backlog.py` / `logs/backlog.txt` (live scan: pinned == live
  1,570/478; 67 mechanical-looking sites / 41 files),
  `logs/scope_sites.txt` (all 205 clock-read lines in the 35 scope
  files), `verify_s149.py` / `logs/verify_s149.txt` (64 CONVERT /
  138 LEAVE), `convert_s149.py` (66 sites),
  `regen_baseline.py` / `logs/regen_baseline.txt` (1,570/478 →
  1,504/470), `ratchet_before/after.xml|txt` (2/2 PASS both),
  `touched_before/after.xml|txt` (1708: 3F → 1708: 3F, identical
  names), `touched3_alone_base.txt` (all 3 fail alone at base),
  `neighbours_before/after.xml|txt` (249: 0F → 249: 0F),
  `stale_before.txt` (FAIL) / `stale_after.txt` (7 passed),
  `regen_census.txt`, `ruff_before/after.txt` (173/173 identical),
  `doctor.log`, `nm_home/`, `base-wt/` (pristine `e70710d0`
  extraction), `tmp/` (pytest TMPDIR).
