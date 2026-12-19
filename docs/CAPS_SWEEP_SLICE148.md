# Caps sweep — slice 148: slice-147 conversion backlog, the mechanical wait/duration sites

## What this slice did

Slice 147 closed the clock-ratchet drift (pinned 798 reads / 176 files
→ 1,683 reads / 490 files) by fixing 94 reads at cause and re-pinning
the rest, and enumerated the leftover: "895 pinned reads remain; 89
across 33 files are mechanical wait/duration sites convertible like
this slice's 94 (largest: `test_browser_user_sessions.py`, 26 sites);
the rest need per-site proof production doesn't compare against the
real clock."

This slice converts that backlog — re-derived from the live scan at
this base, not taken from memory:

- **Converted, 113 sites → `time.monotonic()` in 29 files:** every
  `time.time()` read that AST verification + hand review proves is
  used ONLY for a wait/duration (elapsed-time) computation, never
  compared against a real-clock value. The count is 113, not 89: the
  slice-147 regex classifier undercounted by 29 (23 wait-condition
  companions filed under INLINE-TIME — `if time.time() > deadline:`
  exit checks, multi-line `while` continuations, `deadline -
  time.time()` remaining-timeout arithmetic — and 6 anchor lines
  filed under REL-OFFSET/INLINE-TIME: `end = time.time() + timeout`
  in the partner files, `started = time.time()` in
  `test_gapfix_audit_l8.py`) and overcounted by 5 (DURATION-ANCHOR
  sites in 4 files that fail verification as real-clock-coupled —
  see Diagnosis). 89 − 5 + 29 = 113.
- **Left pinned, 5 sites in 4 files:** the regex-mechanical anchors
  that fail verification — `before` in `test_gapfix_own_domain_mail.py`,
  `test_gapfix_rose3.py`, `test_sched_stuck.py` (each compared against
  a production value minted on the real clock, the exact
  `scheduler_section_b.py:288` shape) and both `t0` sites in
  `test_pass_m2_realtalk.py` (a `now=` seed passed to production, and
  a simulated-past relative seed). Those 4 files convert 0 sites and
  keep their pinned counts.
- **The 2 forbidden anchors untouched:** `planning_p9.py:286` and
  `scheduler_section_b.py:288` were not in the 33-file scope at all
  (their files' only remaining DURATION sites are those anchors) and
  were never converted.
- **Re-pinned:** the ratchet `BASELINE` regenerated from the live
  scan — **1,683 reads / 490 files → 1,570 reads / 478 files**; 12
  files read 0 now and leave the baseline, 17 shrink, 0 grow.

The ratchet passes (2/2) at head. No cap/limit was touched. No test
assertion was weakened; the ratchet test itself is unchanged except
its `BASELINE` data and header comment. No production behaviour
changes: `monotonic` swaps are semantics-identical for waits/durations.

Worktree `~/workspace/nomorals-2.0-gc-s148`, base `7924154c` (slice 147
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s148/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE147.md`, the ratchet test
   (`tests/test_no_direct_clock.py`, incl. its `BASELINE` and the AST
   counter `_count_direct_clock_reads`), and slice 147's scratch
   (`classify.py`, `verify_mech.py`, `convert_mech.py`,
   `regen_baseline.py`, `logs/per_file_categories.txt`).
2. Re-ran the live scan with the test's own counter at base
   (`list_backlog.py`, `logs/backlog.txt`): pinned 1,683 / 490 ==
   live 1,683 / 490, zero mismatches — the base is exactly the
   slice-147 pin. Site categories over all live reads: REL-OFFSET
   519, INLINE-TIME 463, NOW-VAR 461, WAIT-DEADLINE 74, WAIT-COND
   44, DATETIME 41, ASSERT-REAL 41, DURATION-ANCHOR 27, MOCK-RETURN
   7, ASSERT-DURATION 3, DURATION-DELTA 3.
3. Re-derived the backlog: 151 mechanical-looking sites across 70
   files. 89 of them, across the same 33 files slice 147 named, match
   its per-file counts exactly; the other 62 sit in 35 files of the
   ORIGINAL 2026-10-14 baseline, which slice 147 never classified
   (its classification covered drift files only) — those are OUT of
   this slice's scope and are recorded in Leftovers, not converted.
4. Listed every clock-read line in the 33 scope files
   (`logs/scope_sites.txt`, 165 lines) and verified each site with a
   per-site AST checker (`verify_s148.py`, `logs/verify_s148.txt`):
   an anchor is `X = time.time()` or `X = time.time() + N`; it passes
   iff every Load use of that assignment instance sits inside a
   Compare/BinOp that also contains a `time.time()` call (or a
   `time.sleep` arg); a `time.time()` call converts iff it is a
   passing anchor's assignment or sits in a pure-time expression with
   a passing anchor. `X = time.time() - Y` is a duration delta, not
   an anchor (its own uses are plain-number uses — the slice-147
   `dt`-in-f-string shape). Same-name re-assignment in one function
   (two wait loops) is two anchor instances. The v1 verifier's
   re-assignment false positives (6 files) were fixed in v2; every
   remaining LEAVE anchor was read in context by hand (see Diagnosis).
5. Converted exactly the 113 CONVERT lines (`convert_s148.py`,
   asserting one `time.time()` per line), regenerated the `BASELINE`
   from the live scan with the slice-147 script adapted to this slice
   (`regen_baseline.py`, `logs/regen_baseline.txt`, preserving every
   surviving entry's grandfather comment), then re-ran everything
   (ratchet alone + its file, the 33 touched files, the 9-file
   neighbour set, the census gate, ruff, doctor).

## Diagnosis, with per-site evidence

### The 89 → 113 reconciliation

| | Sites |
|---|---|
| Slice-147 regex-mechanical count (33 files) | 89 |
| − regex-mechanical anchors that fail verification (5) | −5 |
| + wait-condition companions filed as INLINE-TIME (23) | +23 |
| + anchor lines filed as REL-OFFSET/INLINE-TIME (6) | +6 |
| **Converted** | **113** |

The 23 companions are part of the same wait loops as the 89 and
MUST convert with them — converting a `deadline = time.time() + N`
assignment but not its `while time.time() < deadline` condition
would mix clocks (a monotonic deadline against a wall-clock now) and
break the wait:

- `if time.time() > deadline:` loop-exit checks (8): booksstall
  `:320,:334`, carry `:89,:103`, docstore `:101,:115`, motion_rungs
  `:252`.
- Multi-line `while` continuations (7): funnel `:216,:250,:286`,
  webnav `:767`, and the `while <cond> and time.time() < deadline:`
  heads (8): commandbuttons `:528`, downloads_pass53 `:461`,
  viewbrowser `:510`, reliability `:143,:189,:255,:275`, takeover_node
  `:406`, voice_livekit `:417`, w85c `:682`.
- Remaining-timeout arithmetic (1): play_preview `:229`
  (`timeout=max(0.1, deadline - time.time())`).
- The `while time.time() < deadline and not rt._test_loop_calls:`
  heads in browser_user_sessions were already counted as WAIT-COND
  by the regex.

The 6 missed anchors: `started = time.time()` (audit_l8 `:236`,
paired with `assertLess(time.time() - started, 10.0)` at `:242` —
a pure duration) and `end = time.time() + timeout` (partner_brain_gate
`:260,:317`, partner_reply_guard `:198,:261`, presencefix `:141` —
the WAIT-DEADLINE regex only matches the literal name `deadline`).

### Converted — per file (113 sites, 29 files)

Every site below was AST-verified (anchor + all its uses pure-time)
and the line text read. Files marked "leaves" read 0 after and drop
out of the baseline.

| File | Sites | Lines | Pinned before → after |
|---|---|---|---|
| `test_arena_profile_clobber.py` | 2 | 176, 177 (`deadline` + `while not store.available and …`) | 5 → 3 (`:63` ×2 + `:68` seeds remain) |
| `test_booksstall_fix.py` | 4 | 314, 320, 325, 334 (two 60 s loops, `if`-exit) | 4 → 0, leaves |
| `test_browser_user_sessions.py` | 26 | 498–499, 513–514, 541–542, 547–548, 686–687, 1176–1177, 1275–1276, 1301–1302, 1321–1322, 1382–1383, 1448–1449, 1540–1541, 1610, 1612 (13 × 5 s loops) | 27 → 1 (`:756` `last_checked` seed remains) |
| `test_carry.py` | 4 | 83, 89, 96, 103 (two 30 s loops, `if`-exit) | 5 → 1 (`:145` `expires_at` seed remains) |
| `test_command_progress_funnel.py` | 6 | 214, 216, 248, 250, 284, 286 (three 2 s loops, continued `while`) | 6 → 0, leaves |
| `test_commandbuttons.py` | 2 | 527, 528 (2 s loop) | 4 → 2 (`:128` `base` + `:644` delete-pending seeds remain) |
| `test_docstore.py` | 4 | 95, 101, 108, 115 (two 30 s loops, `if`-exit) | 4 → 0, leaves |
| `test_download_swarm_boot.py` | 2 | 37, 38 | 3 → 1 (`:123` `updated_ts` seed remains) |
| `test_downloads_pass53.py` | 2 | 460, 461 (5 s cancel loop) | 2 → 0, leaves |
| `test_gapfix_audit_l8.py` | 2 | 236, 242 (`started` + `assertLess(time.time() - started, 10.0)`) | 2 → 0, leaves |
| `test_gapfix_helpdup2.py` | 4 | 525, 526, 539, 540 (two 10 s loops) | 8 → 4 (`:147,:152` + `:302,:412` `base` seeds remain) |
| `test_gapfix_viewbrowser.py` | 2 | 509, 510 | 2 → 0, leaves |
| `test_gapfix_web_adapter.py` | 4 | 30, 31, 151, 153 | 5 → 1 (`:123` typing-until seed remains) |
| `test_gapfix_wemo_c1.py` | 6 | 617, 618, 636, 637, 761, 763 | 7 → 1 (`:296` BinaryState stamp remains) |
| `test_motion_rungs.py` | 2 | 246, 252 (20 s loop, `if`-exit) | 2 → 0, leaves |
| `test_novel_reading_pass.py` | 2 | 122, 123 | 3 → 1 (`:430` seed remains) |
| `test_pairing_bridgefix.py` | 2 | 85, 86 | 3 → 1 (`:618` `code_at` seed remains) |
| `test_partner_brain_gate.py` | 4 | 260, 261, 317, 318 (`end` + `while`) | 6 → 2 (`:305,:311` seeds remain) |
| `test_partner_reply_guard.py` | 4 | 198, 199, 261, 262 (`end` + `while`) | 6 → 2 (`:249,:255` seeds remain) |
| `test_play_download_background.py` | 2 | 203, 208 (`t0` + `elapsed = time.time() - t0`, asserted `< 2.0`) | 3 → 1 (`:416` heartbeat seed remains) |
| `test_play_preview_never_deliverable.py` | 3 | 222, 223, 229 (loop + remaining-timeout) | 3 → 0, leaves |
| `test_presencefix_live_gate.py` | 2 | 141, 142 (`end` + `while`) | 5 → 3 (`:163,:472,:483` `ts` seeds remain) |
| `test_reliability_deaths.py` | 8 | 142, 143, 188, 189, 254, 255, 274, 275 (four 3 s loops) | 8 → 0, leaves |
| `test_shelfware_wiring.py` | 4 | 190, 192, 208, 210 (two 10 s loops) | 5 → 1 (`:81` mission seed remains) |
| `test_takeover_node.py` | 2 | 405, 406 | 4 → 2 (`:215` now-list + `:420` stamp remain) |
| `test_telegramdb_provision.py` | 2 | 225, 226 (30 s loop) | 6 → 4 (`:86,:187,:284,:322` remain) |
| `test_voice_livekit.py` | 2 | 416, 417 | 2 → 0, leaves |
| `test_w85c.py` | 2 | 681, 682 | 2 → 0, leaves |
| `test_webnav.py` | 2 | 765, 767 (continued `while`) | 2 → 0, leaves |

### Left pinned — the 5 verification failures (4 files, 0 converted)

Each was read in context; all are the `scheduler_section_b.py:288`
shape (the anchor is subtracted from / compared against a value
production minted on the real clock), so `monotonic` would change the
asserted outcome, not just the clock:

- `test_gapfix_own_domain_mail.py:106` — `before = time.time()`;
  `assert before + 590 < addr.expires_at < before + 610`, where
  `expires_at` is minted by production's `grab_address()` on the real
  clock. (`:411`'s `now` is the same family: `_tempmail_dies_in(now +
  599)` formats a countdown production judges against real now — a
  frozen/mono now would read ~65 days stale.)
- `test_gapfix_rose3.py:275` — `before = time.time()`;
  `assert 86300 < ban.expires_at - before < 86500`, where
  `expires_at` is minted by production's `_control_tban` (1 d) on the
  real clock. (`:210`'s `now` is passed as `ts=` to production's
  flood check, whose window is judged on the real clock.)
- `test_sched_stuck.py:123` — `before = time.time()`; `delay =
  float(row["next_run"]) - before`, asserted `30 < delay < 120`,
  where `next_run` is computed by the scheduler's `tick()` on the
  real clock. (`:428`'s `now` seeds `created_at: now - 3600` for news
  items production may judge on the real clock — a seed, out of
  scope.)
- `test_pass_m2_realtalk.py:353` — `t0 = time.time()` passed as
  `now=t0` to production `compose_realtalk` and
  `ledger.theme_in_cooldown(now=t0 + 3600)`; production compares
  against stored real-clock stamps. `:416` — `t0 = time.time() -
  30 * 86400`, a simulated-past relative seed passed as `now=` to
  production. Both out of scope (seeds need per-site proof).

The other LEAVE lines in the 29 converted files are seeds / inline
stamps / relative offsets (INLINE-TIME / NOW-VAR / REL-OFFSET) — the
categories the task excludes; they stay pinned and are listed per
file in the table above.

### The 2 forbidden anchors — untouched

`planning_p9.py:286` (`before` anchor; `gap = job["next_run"] -
before - 3600` compares against a production value on the real
clock) and `scheduler_section_b.py:288` (same shape) were not in the
33-file scope, were never converted, and their files' counts are
unchanged (7 and 31). Verified: the live scan shows each file's only
remaining DURATION site is its forbidden anchor.

### The 62 out-of-scope mechanical-looking sites

Re-derivation found 151 mechanical-looking sites across 70 files,
not 89/33 — the extra 62 sit in 35 files of the original 2026-10-14
baseline (`test_audit_r17.py`, `test_audit_r18.py`,
`test_audit_r23.py`, `test_books_sweep.py`, `test_builders_sweep.py`,
`test_challenges.py`, `test_comfy_backend.py`,
`test_concurrency_r9.py`, `test_console_sweep.py`,
`test_group_travel.py`, `test_health_sweep.py`,
`test_missions_g3.py`, `test_mongo_p5.py`, `test_mqtt.py`,
`test_orchestration_p9.py`, `test_os_sweep.py`,
`test_parity14_tg_lifecycle.py`, `test_phone_reliability.py`,
`test_planning_sweep.py`, `test_power_sweep.py`,
`test_proxylab_stream1.py`, `test_r10_startup_shutdown.py`,
`test_resources_full.py`, `test_scheduler_sweep.py`,
`test_shutdown_drain.py`, `test_snapshots.py`,
`test_social_adapters_deep.py`, `test_stream.py`,
`test_stream_sweep.py`, `test_sync.py`, `test_sync_sweep.py`,
`test_travel_sweep.py`, `test_triggers.py`, `test_wave_e_gaps.py`,
`test_workspace_sweep.py`), which slice 147 never classified because
its classification covered drift files only. Many sit under detailed
grandfather comments in the `BASELINE` (e.g. `test_mongo_p5.py`'s H13
comment, `test_gapfix_missedfire.py`'s missed-fire pins) and may be
real-clock-coupled the same way the 5 failures above are — they need
the same per-site AST verification + hand review before any
conversion, in a later slice. They are NOT converted here and their
counts are unchanged.

## What changed

| File | Change |
|---|---|
| 29 test files (table above) | `time.time()` → `time.monotonic()` on verified wait/duration lines only (113 sites) |
| `tests/test_no_direct_clock.py` | `BASELINE` regenerated from the live scan: 1,683/490 → **1,570/478**; 12 entries removed (files at 0), 17 counts changed (table above); grandfather comments preserved; header comment updated to slice 148 |
| `README.md`, `docs/SUITE_RUNTIME.md` | census regen: 2,259,205 → **2,259,193** non-blank non-comment lines (the 12 removed baseline entries), branch `slice147` → `slice148`; test-function count unchanged (53,221) |
| `docs/CAPS_SWEEP_SLICE148.md` | This doc. |

No test added, no test removed, no production file touched. No cap/limit
was touched. No test assertion was weakened.

## Before / after

### Ratchet test alone

| | before (base `7924154c`) | after |
|---|---|---|
| `test_no_direct_clock_reads_grow` | **PASS** (pinned 1,683 / live 1,683, 490 files) | **PASS** |
| `tests/test_no_direct_clock.py` (2 tests) | **2 passed** / 0 failed / 0 skipped (`ratchet_before.xml`) | **2 passed** / 0 failed / 0 skipped (`ratchet_after.xml`) |

### Touched files (33 files, junitxml)

The 29 converted files + the 4 zero-conversion scope files
(`test_gapfix_own_domain_mail.py`, `test_gapfix_rose3.py`,
`test_sched_stuck.py`, `test_pass_m2_realtalk.py` — in the before/after
runs for completeness, unedited).

| | before | after |
|---|---|---|
| collected | 655 | 655 |
| passed / failed / skipped | 621 / **27** / 7 | 620 / **28** / 7 |

The failure sets are identical except one named move, proven not a
slice effect:

- **New failure:** `test_downloads_pass53::
  test_orchestrator_rejects_phantom_success_path` — fails **alone at
  pristine base too** (`phantom_alone_base.txt`, same line-307
  assertion: the report carries no `"direct"` stage), and alone at
  head (`phantom_alone_after.txt`). It passed in the before combined
  run only through test-order state: the failing test's own code path
  never executes the converted wait loop (lines 460–461 belong to a
  later test function in the same file; the phantom test ends at line
  307). Same shape as slice 147's `test_pick_failed_download_keeps_list`
  (order-dependent pre-existing failure, needs its own investigation,
  not a clock fix).

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–147 set.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / **1** / 1 | **249 / 0 / 1** |

The 1 before-failure is the known slots flake
(`test_group_quickstart_moves_estate_money_exactly`): it **passes
alone at base** (`slots_flake_alone_base.txt`, 1 passed) and passes
in the after-run. No new neighbour failure.

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **FAIL** — `'2,259,193 non-blank' not found in README.md` | **7 passed** after the one-step regen (`regen_census.py`, `regen_census.txt`) |

Only the total-line count moved (2,259,205 → 2,259,193: the 12 removed
baseline entries are 12 non-blank non-comment code lines; the removed
grandfather comments don't count). Test functions, test files, total
files, `nomorals/` lines all unchanged.

### Ruff on touched files

- Before (base worktree, 33 scope files + `test_no_direct_clock.py`):
  **36 errors**.
- After (worktree, same 34 files): **36 errors, identical findings**
  — the only diff lines are the slice-147 → slice-148 header text in
  `test_no_direct_clock.py` and the resulting line-number shift of
  that file's pre-existing `SIM114`. No new finding on any line this
  slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s148/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s148/tmp`.

- Exit code: **0**, single attempt, 234 s (~3.9 min), captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 79.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s148/logs/doctor.log`.

## Leftovers

- **Conversion backlog (remaining):** 1,570 pinned reads across 478
  files. Of these, 62 mechanical-looking wait/duration sites across
  35 original-baseline files (listed in Diagnosis) still need the
  same per-site AST verification + hand review before conversion —
  several sit under detailed grandfather comments and may be
  real-clock-coupled. The rest are seeds / inline stamps /
  `datetime.now()` reads needing per-site proof that production does
  not compare them against the real clock. Future slices convert file
  by file; the re-pinned ratchet fails on any further growth. The 2
  forbidden anchors (`planning_p9.py:286`,
  `scheduler_section_b.py:288`) must NOT be converted.
- `test_orchestrator_rejects_phantom_success_path` (downloads_pass53)
  — order-dependent pre-existing failure (fails alone at base, passes
  in the combined before-run); needs its own investigation, not a
  clock fix.
- `test_set_deadline_iso` (planning_p9) — pre-existing time bomb from
  slice 147 (the `2026-12-01` deadline is past relative to real now);
  untouched here.
- `test_pick_failed_download_keeps_list` — order-dependent pre-existing
  failure from slice 147; untouched here.
- The slots flake (`test_group_quickstart_moves_estate_money_exactly`)
  — known combined-run flake, passing alone; needs its own
  investigation if it ever has to go green in combined runs.
- `test_stale_numbers.py` — the census goes stale on every line-count
  change by construction; the one-step regen
  (`~/workspace/cap-sweep-scratch/s142/regen_census.py <worktree>`)
  is the documented remedy, applied here.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.

## Files changed

- 29 test files — `time.time()` → `time.monotonic()` on verified
  lines (113 sites).
- `tests/test_no_direct_clock.py` — `BASELINE` re-pin 1,683/490 →
  1,570/478.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE148.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s148/` —
  `list_backlog.py` / `logs/backlog.txt` (live scan: pinned == live
  1,683/490; 151 mechanical-looking sites / 70 files),
  `logs/scope_sites.txt` (all 165 clock-read lines in the 33 scope
  files), `verify_s148.py` / `logs/verify_s148.txt` (v1 + v2, 113
  CONVERT / 52 LEAVE), `convert_s148.py` (113 sites),
  `regen_baseline.py` / `logs/regen_baseline.txt` (1,683/490 →
  1,570/478), `ratchet_before/after.xml|txt` (2/2 PASS both),
  `touched_before/after.xml|txt` (655: 27F → 655: 28F, one proven
  pre-existing move), `neighbours_before/after.xml|txt` (249: 1F →
  249: 0F), `slots_flake_alone_base.txt` (passes alone at base),
  `phantom_alone_base.txt` (FAIL at base) /
  `phantom_alone_after.txt` (FAIL at head),
  `stale_after.txt` (7 passed after regen), `regen_census.txt`,
  `ruff_before/after.txt` (36/36 identical),
  `doctor.log`, `nm_home/`, `base-wt/` (pristine `7924154c`
  extraction), `tmp/` (pytest TMPDIR).
