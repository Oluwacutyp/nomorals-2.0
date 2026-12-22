# Caps sweep — slice 251: fix the optimal-windows Tuesday time-of-day flake

## What this slice did

Fixes the carried leftover from slice 250 — the pre-existing
time-of-day flake in
`tests/test_content_pipeline.py::test_optimal_windows_fallback_without_data`.
The target passes alone **3/3 plain and 3/3 isolated** after (before:
0/1, failing alone in both modes with the identical symptom), the
full file is **15/15 in both modes**, the 20-file picklist batch stays
**450:450/0/0 in all 3 after runs** (and on the pristine-base before
run too), and the social organ is back to the slice-249 failset
(**1038:1035/2/1** plain and isolated — the flake gone, only the G ×2
`cryptography` pair left).

**The failure, pinned to the line.** On pristine base the test fails
alone, plain and isolated, at `test_content_pipeline.py:86`:
`assert (windows[0].weekday(), windows[0].hour) == FALLBACK_WINDOWS[0]`
— got `(1, 18) == (1, 9)`. `optimal_windows`
(`content_pipeline.py:220-236`) takes the fallback list
`[(1,9),(1,18),(2,9)]`, rolls each slot to its next future
occurrence, and **sorts by that occurrence**. These runs landed on
**Tuesday 2026-12-22 after 09:00 UTC** (alone reproductions 10:49
UTC), so Tuesday 09:00 rolled to next Tuesday (2026-12-29) and
Tuesday 18:00 sorted first. Slice 249's runs were on Monday
2026-12-21, when next-Tuesday 09:00 is still the earliest of the
three — which is why it passed there.

**The fix is test-side, not production-side** (see Triage): the
sorted-by-next-occurrence ordering is the documented contract
("returns the next ``n`` upcoming datetimes at the top windows") and
is what the consumer needs — a slot whose time has already passed
today must not outrank tomorrow's earlier window, and that is exactly
what the rollover + sort does. The test pinned list order
(`FALLBACK_WINDOWS[0]` first) instead of the ordering contract. The
test now asserts the contract live (sorted, all future, all slots in
`FALLBACK_WINDOWS[:3]`) and pins the exact expected datetimes at the
flaky time and three control times through the existing `now=` seam
— no clock frozen, no assertion weakened, no production file touched.

No guard, cap, or policy line was weakened: no production file was
touched, the picklist floor is untouched (`picklist.py:825`
contradicting-artist floor is deliberate owner-reported protection;
bare-title-repost / cover-by-different-artist shapes remain a
behaviour decision for the owner). No test deleted; no assertion
weakened — the one stale pin is replaced by the ordering contract
plus exact controlled-clock pins, which are strictly stronger.

Worktree `~/workspace/nomorals-2.0-gc-s251`, base `3387147f`
(slice 250 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s251/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — the optimal-windows flake on pristine base

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| F1 | **optimal-windows Tuesday flake ×1** | `test_content_pipeline.py` `test_optimal_windows_fallback_without_data` | `assert (windows[0].weekday(), windows[0].hour) == FALLBACK_WINDOWS[0]`, got `(1, 18) == (1, 9)` at `:86` | The test pins `FALLBACK_WINDOWS[0]` (Tue 09:00) as first, but `optimal_windows` sorts fallback slots by next future occurrence, so after 09:00 on a Tuesday the rolled-over Tue 09:00 sorts behind Tue 18:00 | **YES — fixed (test pin)** |

### Why the fix is test-side, not production-side

- **The ordering is correct production behaviour.** The docstring
  contract is "returns the next ``n`` upcoming datetimes at the
  top windows". The rollover (`candidate <= now` → +7 days) plus
  `windows.sort()` makes the list earliest-first, which is what
  the consumer (`weekly_content`, `content_pipeline.py:633`)
  schedules drafts against. Changing production to return
  fallback list order would schedule a next-week slot ahead of a
  slot later today — genuinely wrong, and a behaviour change far
  beyond this flake.
- **The pin is stale, not production.** The test asserted list
  order survives the sort, which is only true while Tuesday 09:00
  is still in the future. Re-pinning to the ordering contract
  keeps the test pinning real behaviour — and the new
  controlled-clock pins assert exact datetimes at the flaky time,
  so the test now *covers* the flake instead of *being* it.
- **Deliberately NOT done:** no change to `optimal_windows`, its
  rollover, or `FALLBACK_WINDOWS`; no new clock read anywhere
  (production keeps its existing `datetime.now()` /
  `time.time()`); no freeze of the wall clock (the live part of
  the test still calls with no `now=` and asserts against the
  real clock); no picklist-floor change; no test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_optwin.py` — `optimal_windows(FakeDB([]), n=3, now=…)` at 7 controlled times (isolated, worktree checkout asserted) | At Tue 2026-12-22 10:00 (the flaky time): `[(1,18),(2,9),(1,9)]` = `[Tue 18:00, Wed 09:00, Tue 2026-12-29 09:00]` — Tue 09:00 correctly rolled to next week. At Tue 08:00 and Mon 10:00: `[(1,9),(1,18),(2,9)]`. At Tue 18:30: `[(2,9),(1,9),(1,18)]` = `[Wed 09:00, Tue 29 09:00, Tue 29 18:00]`. Wed/Thu/Sun: `[(1,9),(1,18),(2,9)]` next week. **All 7 cases: sorted, all future, all pairs in `FALLBACK_WINDOWS[:3]`** |
| alone reproductions (plain) | fails alone plain with the `:86` symptom at 10:49 UTC Tuesday |
| alone reproductions (isolated) | fails alone isolated with the identical symptom — ledger-independent |

## Fix

One test file (`tests/test_content_pipeline.py`, 37 insertions /
1 deletion). No production file touched. No limit, cap, or behaviour
changed. No test added or removed (15 tests before and after).

- **Live part re-pinned to the ordering contract (test pin).**
  The stale `windows[0] == FALLBACK_WINDOWS[0]` pin is replaced
  by: `windows == sorted(windows)` (next occurrence first),
  `all(w > datetime.now())`, and `all((w.weekday(), w.hour) in
  FALLBACK_WINDOWS[:3])` — the contract, asserted against the
  real clock with no `now=` passed.
- **Controlled-clock pins through the existing `now=` seam
  (test pin).** `optimal_windows` already takes `now=` (the same
  seam `test_ws3p1_measurement_spine.py` uses with `now=NOW_DT`);
  the test pins exact datetimes at four controlled times, all
  verified against the base probe before the edit:
  Tue 2026-12-22 10:00 → `[Tue 18:00, Wed 09:00, Tue 2026-12-29
  09:00]` (the flaky time); Tue 18:30 → `[Wed 09:00, Tue 29
  09:00, Tue 29 18:00]`; Tue 08:00 and Mon 2026-12-21 10:00 →
  first window `(1, 9)`, sorted. These are `datetime(...)`
  literals — no new wall-clock read; the file's direct-clock-read
  count stays at its ratchet baseline of 4 (see Clock ratchet).

## Before / after

### Target test (alone, 3 runs each, plain and isolated)

The target passes alone in all 3 after-runs in both modes (6/6;
`runs/alone_optwin_after_plain_r1..3_*` /
`runs/alone_optwin_after_iso_r1..3_*`). Before, it failed alone plain
and isolated with the `:86` symptom. All 6 after-runs landed on
Tuesday 2026-12-22 after 09:00 UTC (11:24 UTC) — inside the flaky
window, so the live part of the test exercised the real flaky time
too, not just the controlled-clock pins.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 1 | 0 / 1 | **1 / 1, 1 / 1, 1 / 1** | **1 / 1, 1 / 1, 1 / 1** |
| full file (15 tests) | 14 / 15 (1 fail) | — | **15 / 15 (exit 0)** plain | **15 / 15 (exit 0)** isolated |

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_content_pipeline.py`), the base blob restored
over the worktree copy via
`git show 3387147f:tests/test_content_pipeline.py` (no stash), and
the target re-run — **it fails again with the identical failset**
(`runs/alone_optwin_negctrl.*`, 1 failure, same `:86`
`(1, 18) == (1, 9)` assertion text) at 11:26 UTC Tuesday, still
inside the flaky window. The fixed file was then restored from the
scratch copy; `diff` of the restored file vs its saved copy empty
and `git diff --stat` back to exactly the fix (1 file, 37
insertions / 1 deletion). The stale pin is what flips the test.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_content_pipeline.py` (15 tests, none added/removed) | 14 / 15 plain (1 fail: the flake) | **15 / 15 (exit 0)** plain and isolated |

One service restart interrupted the `file_after_iso` run mid-flight
(14-byte truncated log, no xml); it was re-run cleanly from scratch
afterwards — the 15/15 isolated result above is the clean re-run,
not the partial.

### Picklist-exercising files in full (20 files)

| | before (pristine base) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 450 / 0 / 0 | **450 / 0 / 0** | **450 / 0 / 0** | **450 / 0 / 0** |
| failure-set diff vs before | — | **empty** | **empty** | **empty** |

Times: before 369.7 s; after1 353.9 s, after2 ~322 s, after3
~331 s. The batch was already green on base; the change introduces
no new failure. The digest time-of-day flake did not appear in any
run this slice: all batches ran after 06:00 UTC (first batch
10:49 UTC), so
`test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
passes throughout, as slices 244–250 documented it does after the
hour.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (pristine base) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

Times: before 367.2 s, after 310.8 s. The 5 remaining failures are
the triage leftovers, unchanged: camel ×1
(`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 249 after (plain / isolated) | before plain | after plain | after isolated |
|---|---|---|---|---|
| collected | 1038 | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | 1034 / 3 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure-set diff vs slice 249 | — | flake + G ×2 | **empty** | **empty** |

Times: before 1072.6 s (~17m53s), after plain 1114.4 s
(~18m34s), after isolated 1212.1 s (~20m12s), single attempt
each, all completed cleanly. The before run shows the flake
(`test_optimal_windows_fallback_without_data`) on top of the G ×2
pair (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`
— `cryptography` missing in this cell). Both after runs are back
to exactly slice 249's failset in both modes (diffed against
slice 249's `social_after_plain_failset.txt` /
`social_after_iso3_failset.txt`: empty). All after runs landed on
Tuesday after 09:00 UTC — inside the flaky window — so the flake's
absence is real evidence, not a time-of-day escape.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before plain | after plain | after isolated |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | same | same |

Plain ~200 s before, ~191 s after each; single attempt each, all
completed cleanly. No live-test flake on any run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_content_pipeline.py` | 2 findings: I001 import sort, SIM222 `or True` | **same 2 findings, identical** (only line numbers shifted by the edit) |

No new ruff finding from this slice. Both findings are pre-existing
(the unsorted import block and the `assert ... or True` in
`test_pipeline_queues_for_review_not_posted`); neither is in the
touched test and neither was changed.

## Clock ratchet

`tests/test_no_direct_clock.py` **2/2 (exit 0)** after, run
isolated (`runs/ratchet_after.txt`). The fix adds no clock read:
the file's direct-clock-read count stays at its baseline of **4**
(`_ts` line 40, `test_optimal_windows_detects_peak` line 79, the
fallback test line 95, `test_pipeline_schedules_at_windows` line
197) — the new controlled-clock cases are `datetime(...)`
literals through the existing `now=` seam, and production keeps
its existing reads. No re-pin needed; pinned total unchanged.

## Census

Counts moved, so the census was regenerated with the script's own
method (`~/workspace/cap-sweep-scratch/s142/regen_census.py`):
test functions **53,335** (unchanged), test files 2,561
(unchanged), total files 5,868 (unchanged), `nomorals/` lines
1,472,370 (unchanged), `nomorals/` files 3,280 (unchanged) —
but **total non-blank, non-comment Python lines 2,264,245 →
2,264,263 (+18)**, from the test edit's non-blank non-comment
lines. README 3 spots + `docs/SUITE_RUNTIME.md` updated in the
same commit (branch `feat/games-classes-improve-slice251`,
measured 2026-12-22); no `.py` file added/removed between regen
and commit. `tests/test_stale_numbers.py` **7/7 (exit 0)** after
(`runs/stale_numbers_after.txt`).

## nm doctor (isolated)

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s251/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s251/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointing at it — **exit 0** (health report only;
never claimed as "Devon: ready"). Full log:
`~/workspace/cap-sweep-scratch/s251/doctor.log` (80 lines, 231 s).
Headline: `NoMorals Core 0.1.0  profile=workstation`, schema v0
(empty fresh DB, 96 pending, read-only), 3 process workers, disk
ok. Same shape as slice 250's doctor run (mock provider warning,
native libs falling back to pure Python, unprovisioned rungs
reported as on-demand).

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,704 files) and after all plain
runs. The plain pytest runs leaked 11 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and ten generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 11 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s251/realhome_leaked/`. After the
move, the final file-list diff vs before is empty. No probe
pollution: every probe ran with isolated `NM_HOME`.

## Leftovers

- **The optimal-windows Tuesday flake is now closed.** The
  social organ is back to the slice-249 failset (G ×2 only) in
  both modes, and the test itself pins the flaky time.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  this slice's scope — it did not fire this slice (all batches
  ran after 06:00 UTC).
- **Observed in earlier slices, not this slice's scope**
  (carried from slice 250): the delivery-celebration
  lambda-arity DEBUG line (`_celebrate_delivery` lambda missing
  `media_ref`) and the `play_download_jobs` schema drift
  (`no column named requester` / `no such table`). Neither was
  re-observed here; recorded for a later slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice
  (**2 failures, 0 errors**): G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)
- The picklist floor's ambiguous shapes (bare-title reposts,
  covers by a different artist) remain a behaviour decision for
  the owner — untouched by this slice.

## Files changed

- `tests/test_content_pipeline.py` — the stale
  `windows[0] == FALLBACK_WINDOWS[0]` pin replaced by the
  ordering contract (sorted, all future, slots in
  `FALLBACK_WINDOWS[:3]`) plus exact controlled-clock pins at
  Tue 2026-12-22 10:00 (the flaky time), Tue 18:30, Tue 08:00,
  and Mon 2026-12-21 10:00 via the existing `now=` seam
  (37 insertions / 1 deletion, no test added/removed).
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen: total
  lines 2,264,245 → 2,264,263, branch/date re-pinned to slice
  251 (same commit; `test_stale_numbers.py` 7/7 after).
- `docs/CAPS_SWEEP_SLICE251.md` — this file.
