# Caps sweep — slice 252: fix the deadthings digest time-of-day flake

## What this slice did

Fixes the carried leftover from slices 244–251 — the pre-existing
time-of-day flake in
`tests/test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`.
The target passes alone **3/3 plain and 3/3 isolated** after (before:
it passes alone at the current clock in both modes, but fails at a
controlled small-hours clock — see Triage), the full file is
**37/37 in both modes** (36 + 1 new test), the 20-file picklist batch
stays **451:451/0/0 in all 3 after runs** (450 on the pristine-base
before run + the 1 new test), and the social organ is unchanged
(**1038:1035/2/1** plain and isolated — the G ×2 `cryptography`
pair only).

**The failure, pinned to the line.** On pristine base the test
pins `now` to noon today
(`test_deadthings_music_party.py:384`,
`datetime.now().replace(hour=12, minute=0, second=0,
microsecond=0).timestamp()`) while the five posts are stamped at
the real clock by `GroupStore.system_post`
(`nomorals/community/groups.py:312-333`,
`created_at=_now()`, `_now` at `:106` = `time.time()`). The tick
(`run_themed_group_digest_tick_once`, `groups.py:1756-1846`)
counts a group "busy" only when at least 5 posts fall in the last
6h before `now` (`groups.py:1777`, `window_s = 6 * 3600`;
`groups.py:1786-1788`, `recent = [p for p in posts if
p.created_at >= tick_now - window_s]`). In the small hours UTC
the posts land ~12h before noon — outside the window — so the
group is skipped (`summary == {'ok': True, 'groups': 1,
'published': [], 'skipped': 1, 'failed': []}`) and `assert
summary["published"]` fails. Every run this slice landed after
06:00 UTC, so the flake never fired in a live batch; it was
reproduced at a controlled clock instead (see Triage).

**The fix is test-side, not production-side** (see Triage): the
6h recency window is the correct contract — a digest tick at noon
should only count posts from the last 6h — and the tick already
takes `now` explicitly. The test pinned an inconsistent
`now`/post-time pair. Both clocks now come from one frozen clock
(`tests.frozen_clock`): the posts are stamped at `MIDDAY_TS` via
the `groups._now` seam `system_post` already uses, and the tick
is driven at the same `MIDDAY_TS`. A second test drives the
flaky-window geometry on a controlled clock (small-hours posts,
morning tick) and pins the window contract. No clock is frozen
in a way that hides real behaviour — the tick is still driven
through its real `now=` seam and the window is still asserted
(the second test proves posts 5h old publish and posts 12h old
do not) — and no assertion is weakened: the publish + watermark
assertions are unchanged, and the new test adds a quiet-hours
hold assertion the old test never had.

No guard, cap, or policy line was weakened: no production file
was touched, the picklist floor is untouched (`picklist.py:825`
contradicting-artist floor is deliberate owner-reported protection;
bare-title-repost / cover-by-different-artist shapes remain a
behaviour decision for the owner). No test deleted; no assertion
weakened.

Worktree `~/workspace/nomorals-2.0-gc-s252`, base `3712aba2`
(slice 251 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s252/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — the deadthings digest flake on pristine base

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| F1 | **deadthings digest time-of-day flake ×1** | `test_deadthings_music_party.py` `test_digest_tick_publishes_busy_group_and_watermarks` | `assert summary["published"]`, got `{'ok': True, 'groups': 1, 'published': [], 'skipped': 1, 'failed': []}` | The test pins `now` to noon today while `system_post` stamps posts at the real clock; before 06:00 UTC the posts are 6–12h before noon, outside the tick's 6h recency window, so the group is not "busy" | **YES — fixed (test clocks)** |

### Why the fix is test-side, not production-side

- **The window is correct production behaviour.** "Busy" means
  at least 5 posts in the last 6h before the tick — that is the
  documented cadence ("same 6h cadence" as the WhatsApp digest,
  `groups.py:1720-1731`) and the watermark is per-window. A tick
  at noon counting a post from 02:00 would publish a digest
  about a conversation 10h cold; widening the window (or
  anchoring it to the newest post instead of `now`) would change
  what "busy" means for every group, far beyond this flake.
- **The pin is inconsistent, not production.** The test drove
  the tick at noon and seeded posts at the real clock — two
  different clocks. The tick already takes `now=` explicitly
  and `system_post` already stamps through the module-level
  `_now()` seam, so the test can put both on one frozen clock
  with no production change at all.
- **Deliberately NOT done:** no change to the tick, its 6h
  window, `THEMED_DIGEST_MIN_MESSAGES`, the watermark, or the
  quiet-hours gate; no new clock read anywhere (production
  keeps its existing `time.time()` in `_now()`); no freeze of
  the wall clock in production; no picklist-floor change; no
  test deleted. The neighbouring
  `test_digest_tick_skips_quiet_group` is untouched — it pins
  `now` to a `datetime(...)` literal (02:30) and its assertion
  (`published == []`) holds at any real hour, since the
  quiet-hours gate holds the digest regardless of recency.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_flake.py` — calls the real test function with the clock faked to 02:00 / 07:00 / 12:00 today (test module's `datetime.now()` + `groups._now()` both patched; isolated HOME/NM_HOME) | At posts@02:00, now=noon: **FAIL** — `{'ok': True, 'groups': 1, 'published': [], 'skipped': 1, 'failed': []}`, the exact flake symptom. At posts@07:00 and posts@12:00: **PASS**. The mechanism is pinned: the 6h window, not the gate or the watermark, is what drops the group (the tick never reaches the gate) |
| alone reproductions (plain, current clock 12:41 UTC) | passes alone plain — outside the flaky window, as slices 244–251 documented |
| alone reproductions (isolated, current clock) | passes alone isolated — same |

## Fix

Two test files (58 insertions / 3 deletions in the digest file;
5 insertions / 1 deletion in the ratchet file). No production
file touched. No limit, cap, or behaviour changed. One test
added (37 tests in the file after, 36 before).

- **Digest test re-pinned to one frozen clock (test clocks).**
  `test_digest_tick_publishes_busy_group_and_watermarks` now
  takes `monkeypatch`, builds a `FrozenClock()` (noon local on
  the fixed date, `tests/frozen_clock.MIDDAY_TS`), patches
  `nomorals.community.groups._now` to `clock.now` so
  `system_post` stamps the five posts at `MIDDAY_TS`, and
  drives the tick at `now=MIDDAY_TS`. The publish, group, and
  feed assertions are unchanged; the second tick
  (`now + 60`) still proves the watermark skip. The
  `datetime.now()` noon pin is gone, so the test reads no wall
  clock at all.
- **New test pins the flaky window on a controlled clock (test
  clocks).**
  `test_digest_tick_small_hours_posts_count_at_morning_tick`
  seeds 5 posts at 03:00 on the fixed date (a `FrozenClock` on
  a `datetime(...)` literal), ticks at 03:30 — the posts are
  30 min old (inside the window) but quiet hours hold the
  routine digest, so it asserts `published == []` and
  `skipped >= 1` (and, by the 08:00 publish below, that the
  hold did NOT watermark) — then advances the clock to 08:00
  and ticks again: the same posts are 5h old, inside the 6h
  window and outside quiet hours, so the digest publishes and
  the feed carries "While you were away". This is the geometry
  the old noon pin got wrong (posts 12h before the tick fell
  outside the window); here the same window contract is
  asserted with both clocks controlled, so it passes at any
  real hour.
- **Clock ratchet re-pinned 9 → 8 (test pin).**
  `tests/test_no_direct_clock.py`: the removed
  `datetime.now()` drops `tests/test_deadthings_music_party.py`
  from 9 direct clock reads to 8 (AST-verified); the baseline
  entry is re-pinned with a slice-252 comment. The new test
  adds no read (`datetime(...)` literals and `FrozenClock`
  only). No production clock read added or removed.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

Both digest tests pass alone in all 3 after-runs in both modes
(12/12; `runs/alone_tgt_final_plain_r1..3_*` /
`runs/alone_tgt_final_iso_r1..3_*`). Before, the original test
passed alone at the current clock (12:41 UTC, outside the flaky
window) in both modes — and failed at a controlled 02:00 clock
(see Triage). The fixed test also passes when driven at a
controlled small-hours clock: `probe_flake.py` re-run on the
fixed tree gives **02:00 PASS, 07:00 PASS, 12:00 PASS** (the
probe's exit code is 1 only because its summary logic expects
the base behaviour — 02:00 failing — which is exactly what the
fix changed).

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone (original test) | 1 / 1 (at 12:41 UTC) | 1 / 1 | **2 / 2, 2 / 2, 2 / 2** (both tests) | **2 / 2, 2 / 2, 2 / 2** (both tests) |
| full file (36 → 37 tests) | 36 / 36 plain | 36 / 36 isolated (file run in the before state was not taken; the target alone runs + the batch prove the base file green after 06:00 UTC) | **37 / 37 (exit 0)** plain | **37 / 37 (exit 0)** isolated |

Negative control: the fixed files were copied to scratch
(`negctrl_fixed_test_deadthings_music_party.py`,
`negctrl_fixed_test_no_direct_clock.py`), the base blobs
restored over the worktree copies via
`git show 3712aba2:<file>` (no stash), and the controlled-clock
probe re-run — **the base test fails again at 02:00 with the
identical failset** (`{'ok': True, 'groups': 1, 'published':
[], 'skipped': 1, 'failed': []}`, `probe_flake_base.py`
exit 0) while 07:00 and 12:00 pass, exactly the pristine-base
triage result. The base test alone via pytest at the current
real clock (14:16 UTC) **passes** — the control window has
moved past the flaky time, which is why the controlled-clock
probe is the operative control, not the live alone run. The
fixed files were then restored from the scratch copies; `diff`
of each restored file vs its saved copy empty and `git diff
--stat` back to exactly the fix (4 files: 2 test files + README
+ SUITE_RUNTIME census re-pin). The inconsistent clock pair is
what flips the test.

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_deadthings_music_party.py` (36 → 37 tests, +1 new) | 36 / 36 plain (after 06:00 UTC) | **37 / 37 (exit 0)** plain and isolated |
| `tests/test_no_direct_clock.py` (2 tests) | 2 / 2 plain | **2 / 2 (exit 0)** plain (with `test_stale_numbers.py` 7/7, 9/9 total — see Census) |

### Picklist-exercising files in full (20 files)

| | before (pristine base) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 451 | 451 | 451 |
| passed / failed / skipped | 450 / 0 / 0 | **451 / 0 / 0** | **451 / 0 / 0** | **451 / 0 / 0** |
| failure-set diff vs before | — | **empty** | **empty** | **empty** |

Times: before 386.7 s; after1 357.7 s, after2 348.8 s,
after3 348.9 s. The +1 collected is the new small-hours test;
the failset diff is empty. The batch was already green on base
(all runs landed after 06:00 UTC, so the digest flake never
fired in a live batch this slice); the change introduces no new
failure.

One service restart interrupted the first after1 attempt
mid-flight (15% through, no xml); per the slice pattern the
whole after set was re-run from scratch afterwards — the
451/0/0 results above are the clean re-run, not the partial.
The re-run also covered a one-line ruff fix applied in between
(the new test's inline import, parenthesised → single-line;
semantically identical — see Ruff), so all three after batches
ran on the final tree.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

Times: before 331.0 s, after 298.0 s. The 5 remaining failures
are the triage leftovers, unchanged: camel ×1
(`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 251 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 251's after set** (diff empty) | **identical to plain after** and to slice 251's isolated after set |

Plain run: ~18m17s (1097.1 s), isolated run: ~19m57s
(1196.6 s), single attempt each, both completed cleanly. No
test flips in either direction — expected: no touched file is
in the social 49 (verified by grep) and no production code
changed. The 2 failures are the same G ×2
`cryptography`-missing pair:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

Plain ~200 s, isolated ~184 s, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched files

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_deadthings_music_party.py` | 9 findings (I001 import sort ×7, F401 unused import ×2) | **9 findings, identical set** (only line numbers shifted) |
| `tests/test_no_direct_clock.py` | 2 findings (F401 `pytest` unused, SIM114 combine `if`) | **2 findings, identical** |

No new ruff finding from this slice. One finding was caught
and fixed in-slice: the new test's first-draft parenthesised
inline import tripped I001 (10 vs 9); rewriting it as the
single-line form — the form ruff itself suggests, and the same
shape the neighbouring tests are already flagged for in base —
brings the count back to 9 with an identical finding set. The
remaining findings are pre-existing in both files and untouched
by this slice.

## Clock ratchet

The fix removes one direct clock read (`datetime.now()` in the
digest test) and adds none — the file's AST count drops 9 → 8,
so `tests/test_no_direct_clock.py` was re-pinned 9 → 8 with a
slice-252 comment. No production clock read added or removed.
Its state: **2/2 at base and after** (run together with
`test_stale_numbers.py`: 9/9, exit 0 after the census re-pin;
before the re-pin the stale
`test_test_and_line_counts_in_docs` failed exactly as expected,
8/9, which is the signal the counts moved).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s252/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s252/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s252/tmp`.

- Exit code: **0**, single attempt, ~3m49s (228.7 s), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–251. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s252/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,704 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`
(`test_profiles.py` writes them via `nm_path` to the real home).
Per the slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s252/realhome_leaked/`. Final
file-list diff vs the before snapshot: empty — the real home is
exactly as it was by file list. No probe pollution: every probe
ran with isolated `NM_HOME`.

## Census

Regen was required: the fix adds 1 test function and 35
non-blank, non-comment lines (the new test, the frozen-clock
wiring, and comments), so test functions moved 53,335 →
**53,336** and total lines moved 2,264,263 → **2,264,298**
(the first regen measured 2,264,299; the in-slice ruff fix
collapsed a 2-line import to 1 line, so a second regen measured
2,264,298 and the docs were re-pinned to that). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between the final regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,298**, test functions
**53,336**, test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,370 (unchanged),
`nomorals/` files 3,280 (unchanged).

## Leftovers

- **The deadthings digest clock-flake is now closed.** The test
  pins both clocks to `MIDDAY_TS`, and the new small-hours test
  pins the flaky-window geometry on a controlled clock — the
  last of the time-of-day flakes recorded across slices 244–251.
- **The demonstrator header pin** (from slice 247's leftovers):
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only — every earlier assertion in the test now
  passes): cluster E styled-header drift, same family as slices
  245/246's pins, but NOT one of the batch's cluster-E failures
  — the demonstrator file is not among the 20 picklist files.
  Left deliberately; fixing it belongs with cluster E (or its
  own slice), not silently folded into this one.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — fired in slices 239/242/244/247, but in none of this slice's
  batches. Still unfixed: a synchronous-flush or retrying
  assertion in that test would be the fix, not a production
  change that alters live card behaviour; not this slice's scope.
- **Observed in earlier slices, not this slice's scope**
  (carried from slice 251): the delivery-celebration
  lambda-arity DEBUG line (`_celebrate_delivery` lambda missing
  `media_ref`) and the `play_download_jobs` schema drift
  (`no column named requester` / `no such table`). Neither was
  re-observed here; recorded for a later slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)
- The picklist floor's ambiguous shapes (bare-title reposts,
  covers by a different artist) remain a behaviour decision for
  the owner — untouched by this slice.

## Files changed

- `tests/test_deadthings_music_party.py` — digest test re-pinned
  to one frozen clock (`MIDDAY_TS` for the tick's `now` and for
  post timestamps via the `groups._now` seam) + new
  `test_digest_tick_small_hours_posts_count_at_morning_tick`
  (03:00 posts, 03:30 quiet-hours hold, 08:00 publish) +
  `tests.frozen_clock` import (58 insertions / 3 deletions).
- `tests/test_no_direct_clock.py` — ratchet re-pin 9 → 8 for
  the digest file + slice-252 comment (5 insertions /
  1 deletion).
- `README.md` — census re-pin (test functions 53,335 → 53,336;
  total lines 2,264,263 → 2,264,298; measured branch
  slice251 → slice252), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE252.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s252/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners), `runs/`
  (picklist before + after ×3 (plus the killed partial after1
  attempt, `picklist_picklist_after1.txt` 15% truncated) +
  targets alone before plain/iso + after plain/iso ×3
  (`tgt_after_*`, `tgt_final_*`) + restore check +
  negctrl base alone + full-file plain/iso (`dt_after_*`,
  `dt_final_*`) + clock/stale (`clock_after_*`,
  `clock_after2_*`, `clock_final_*`) + commerce before/after +
  social plain + isolated + neighbours plain + isolated
  `.txt/.xml`, `*_failset.txt` files),
  `probe_flake.py` / `probe_flake_base.py` (pristine-base and
  fixed-tree controlled-clock reproductions),
  `negctrl_fixed_test_deadthings_music_party.py` /
  `negctrl_fixed_test_no_direct_clock.py` (negative-control
  restore sources), `doctor.log`, `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the 6 moved files),
  `ruff/` (base + after outputs), `tmp/` (emptied at the end;
  isolated-home dirs deleted).
