# Caps sweep — slice 229: close the clock-ratchet drift on `test_games_economy_branch`

## What this slice did

Closes the one clock-ratchet drift slice 212 recorded:
`tests/test_no_direct_clock.py` fails at base on
`tests/test_games_economy_branch.py` — **11 direct clock reads,
above baseline 9**. The 2 extra reads are both slice 204's
`time.time() + 60` party-`starts_at` seeds, and both are frozen to
`MIDDAY_TS + 60` at cause: production only checks `starts_at <= 0`
and no driven path compares it to the real clock, so the frozen
seed cannot change the outcome. The file stays at baseline 9 — no
re-pin of the file, no production code touched, no test skipped or
deleted, no `.py` file added or removed. The header pin is
corrected in the same commit: the pinned total is **1,496/469**,
not 1,495/469 — slice 213's `test_telegram_dm_loop.py` 4→5 re-pin
moved the sum without updating the header comment (proven by
summing the dict at the slice-203 head, 1,495, vs the slice-213
head, 1,496). Live total after the fix is 1,496/469, matching the
pin exactly.

Worktree `~/workspace/nomorals-2.0-gc-s229`, base `aa698a00`
(slice 228 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s229/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note),
isolated runs used scratch `HOME`/`NM_HOME`.

## The failure (at base, reproduced)

`tests/test_no_direct_clock.py` alone at base
(`runs/ratchet_before.xml`): **1 failed / 1 passed**:

```
E       AssertionError: tests/test_games_economy_branch.py: 11 direct clock reads, above baseline 9 — use tests.frozen_clock instead
```

Only that file drifts. Live counts at base (AST probe,
`probe_reads.py`): pinned total 1,496 / 469 files (the dict sums
to 1,496, not the 1,495 the header comment still claimed), live
total **1,498 / 469 files** — the +2 is exactly this file.

## Classification of the 2 extra reads

The 11 reads sit at lines 392, 467, 472, 602, 616, 622, 628, 632,
639, 1043, 1098. The 9 at slice 203's pin are the first nine;
the 2 new ones are 1043 and 1098. `git log` on the file shows
exactly one slice touched it between slice 203's pin and slice
212's observation — **slice 204** (`e8691da7`), which added the
two `dj_request` tests; the diff (`git diff 00bb8409 e8691da7`)
adds precisely these two reads and nothing else clock-related.

| # | Line (base) | Test | Read |
|---|---|---|---|
| 1 | 1043 | `test_gshop_dj_request_jumps_queue_without_token_roundtrip` | `mgr.create_party(_GKEY, "Friday Party", time.time() + 60, host="host1")` |
| 2 | 1098 | `test_gshop_dj_request_never_loses_paid_buy_to_failure` (leg 2) | same `create_party` call |

Both are the same shape: a `starts_at` seed passed to production.
Anchor + uses + companions, checked by reading the driven path:

- `create_party` (`nomorals/community/parties.py:655-661`) checks
  only `starts_at <= 0` — `MIDDAY_TS + 60` is positive, so the
  check passes identically. It also creates the linked event via
  `events.create_event`, which checks only `starts_at <= 0`
  (`nomorals/community/events.py:448`); the calendar sync is a
  no-op when unwired (`_sync_calendar`, `events.py:504-513`).
- `start_party` (`parties.py:734-739`) reads state, never
  `starts_at`. `request_track` (`parties.py:773-798`) reads state,
  the flood cap, and the token store; its `requested_at` is
  stamped by production itself. `vote_track` (`parties.py:800+`)
  reads state only. `queue_ranked` (`parties.py:338-346`) sorts by
  priority, votes, `requested_at` — never `starts_at`.
  `PartyStore.live` (`parties.py:482-486`) matches on `state ==
  "live"` only. The `_control_gshop` dj_request handler
  (`runtime_group.py:21363-21400`) calls `store.live(key)` and
  `request_track(..., priority=True)` — no `starts_at` read.
- The only real-clock comparisons of `starts_at` in the codebase
  are `CommunityEvent.is_past` (`events.py:361-363`), used by the
  event-listing and event-close paths (`events.py:540/549/663/832/
  1183`) — none of which these tests drive. The frozen seed
  therefore cannot read "past on the real clock" on any driven
  path, the failure mode the H-series grandfatherings guard
  against.
- The forbidden anchors (`planning_p9.py:286`,
  `scheduler_section_b.py:288`) were not touched.

So both reads are **convertible, not grandfatherable**: freeze
them, keep the baseline at 9. A re-pin would have hidden two
reads that production never judges against the real clock.

## Fix

`tests/test_games_economy_branch.py` only (19 insertions /
4 deletions):

- Both tests: `time.time() + 60` → `MIDDAY_TS + 60`, with the
  local `import time` replaced by
  `from tests.frozen_clock import MIDDAY_TS` (placed after the
  `nomorals` imports, per the file's isort order — ruff I001
  clean). Each test gains a comment naming the freeze-safety
  argument above.
- `tests/test_no_direct_clock.py`: header comment only — the
  slice-213 and slice-229 notes quoted above; the `BASELINE` dict
  itself is untouched (the file stays at 9).

## Determinism proof (on the fixed code)

The conversion is its own proof: the two tests pass with the
seed frozen to a 2026-10-14 instant that is ~67 days in the past
on the real clock. Had any driven path compared `starts_at` to
the real clock, the party would have read as long-past and the
queue/token assertions would have failed. Both tests pass in
full-file runs before (48/48) and after (48/48) — see below.

## Before / after

### Clock ratchet — `tests/test_no_direct_clock.py` (2 tests)

| | before | after (×3) |
|---|---|---|
| passed / failed | **1 / 1** (11 vs baseline 9) | **2 / 0** (all three runs) |
| live vs pinned total | 1,498 live vs 1,496 pinned (469 files) | **1,496 live vs 1,496 pinned (469 files)** |
| `tests/test_games_economy_branch.py` | 11 live, baseline 9 | **9 live, baseline 9** |

Negative control: the base blobs of both touched files were
restored via `git show` (never `git stash`) and the ratchet was
re-run — **it fails again** (`ratchet_negctl.xml`: 1 failed /
1 passed, the same 11-vs-9 assertion). The fixed files were then
restored and `git diff` is exactly the fix above.

### Own test file — `tests/test_games_economy_branch.py` (48 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | **48 / 0 / 0** | **48 / 0 / 0 — identical** |

### Social organ tests (49 files, slice-206 definition)

| | slice 228 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 228's after set** (`SOCIAL-PLAIN-FAILSET-IDENTICAL-TO-S228-AFTER`) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and to slice 228's isolated after set |

Plain run: 1,029 s (~17m09s), second attempt — the first attempt
was killed by a runtime restart at ~30% progress (no junitxml
written, partial `social_after_plain.txt` only); per the guards
the whole set was re-run from scratch once and both attempts are
reported here; the partial run is never reported as complete.
Isolated run: 1,155 s (~19m15s), single attempt, completed
cleanly. No test flips in either direction.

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
| skip | `test_9_boomplay_search_live` (http_403) | same test (http_403) |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

## Ruff on the touched files

Base blobs (`git show aa698a00:<path>`, read via
`--stdin-filename` so the test-file import rules apply) vs
worktree files after:

| file | base | after |
|---|---|---|
| `tests/test_games_economy_branch.py` | 9 errors | **9 errors, identical set** |
| `tests/test_no_direct_clock.py` | 2 errors | **2 errors, identical set** (only line numbers shifted +11) |

Pre-existing, untouched: econ file — `F841` unused `out`,
4× `I001` unsorted import blocks, `F401` unused `PlayerStore`,
3× `F401` unused local `import time` (in other tests, not the
two converted here); ratchet file — `F401` unused `pytest`,
`SIM114` combine-if. Nothing on any changed line is new. (Ruff
is `~/.venv-s10/bin/ruff` 0.17.7, run from inside the worktree;
bare `ruff` is not on PATH in this cell.)

## Clock ratchet — final state

**Pass.** `tests/test_no_direct_clock.py` 2/0 in all 3
after-runs; pinned total 1,496/469, live total 1,496/469. The
slice-212 drift is closed by conversion, and the header pin now
states the true total (1,496/469) instead of the stale 1,495/469.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s229/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s229/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s229/tmp`.

- Exit code: **0**, single attempt, ~225 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  no LLM provider configured (scripted mock provider), native libs
  (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`) not built
  — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–228. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s229/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,702 files) and after. The plain
pytest runs leaked 6 test files into the real home — the usual
failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s229/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars showed in
this slice's final diff.)

## Census

No regen needed: no `.py` file and no test was added or removed,
and the fix adds only comment lines plus line-neutral swaps
(`import time` → `from tests.frozen_clock import MIDDAY_TS`,
`time.time() + 60` → `MIDDAY_TS + 60`), so no count moves.
`tests/test_stale_numbers.py` **7/7** at base and **7/7** after
(`stale_before.xml`, `stale_after.xml`).

## Leftovers

- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Slice 213's gapfix192 `/game` failover note — recorded, not
  fixed here (out of scope for this slice).
- The 9 remaining grandfathered reads in
  `tests/test_games_economy_branch.py` (lines 392, 467, 472, 602,
  616, 622, 628, 632, 639) stay pinned at baseline 9; each is its
  own later slice if conversion is ever wanted there.

## Files changed

- `tests/test_games_economy_branch.py` — the fix (both slice-204
  `starts_at` seeds frozen to `MIDDAY_TS + 60` + freeze-safety
  comments).
- `tests/test_no_direct_clock.py` — header comment only (slice-213
  and slice-229 notes; pinned total corrected 1,495/469 →
  1,496/469; `BASELINE` dict untouched).
- `docs/CAPS_SWEEP_SLICE229.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s229/` —
  `probe_reads.py` (AST read sites + live/pinned totals),
  `run_social.sh` / `run_n9.sh` (repeat runners), `failset.py`
  (junitxml extractor), `social_files.txt` (organ file list),
  `runs/` (`ratchet_before`, `ratchet_after1/2/3`,
  `ratchet_negctl`, `econ_before/after`, `stale_before/after`,
  `social_after_plain` (+ the restart-killed first attempt's
  partial txt), `social_after_iso`,
  `neighbours9_after/after_iso` `.txt/.xml` +
  `*_failset.txt`), `ruff/` (base blobs + base/after outputs),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗), `negctl/` (fixed-file
  backups for the negative control), `iso_home_after_iso/` +
  `iso_nmhome_after_iso/` + `iso_home_n9_after_iso/` +
  `iso_nmhome_n9_after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `tmp/` (pytest TMPDIR).
