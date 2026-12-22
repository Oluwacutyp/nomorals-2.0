# Caps sweep — slice 249: fix cluster H, the CardStore.save flake

## What this slice did

Fixes cluster H from slice 242's triage — the last open item of
the 51 picklist-file failures arc (slices 242–248 fixed 51/51;
see the closing tally in `docs/CAPS_SWEEP_SLICE248.md`). The
one-off flake in
`tests/test_living_chat_p2.py::TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
(`back.message_id 'm1' != 'm2'`) is now fixed at its cause,
test-side, with a synchronous flush: the test drains the
fire-and-forget card writes before reading the durable record
back. The flaky target passes alone **10/10 plain and 5/5
isolated** after (before: 1 failure in 10 plain, 1 in 10
isolated), the full file is 33/33 in both modes, and the 20-file
picklist batch is **450:450/0/0 in all 3 after runs** (before
batch on pristine base was also 450:450/0/0 — the flake did not
fire in that one batch, as a ~1-in-10 flake need not; the
before rate is established by the alone runs and the probe).

**The race, pinned to a line.** `revise()` submits TWO saves of
revision 2 through `CardStore.save` (`living_cards.py:382-385`,
`db.submit` fire-and-forget via the DB actor): the first from
`_apply_revision` (`living_cards.py:832`), still carrying the
old message id `m1`; the second from `_deliver_now`
(`living_cards.py:927`) with the fresh-send id `m2`. The
store's read-your-writes overlay `_pending` reconciles by
**revision only** (`_read`, `living_cards.py:429`:
`stored.revision < pending.revision`) — so if the first write
lands while the second is still queued, the read serves the
durable rev-2/`m1` row and evicts the `m2` overlay
(`:436` `del self._pending[card_id]`). Probe `probe_h.py`
(20 identical flows on pristine base, isolated home) shows it
directly: 1/20 runs read `back.message_id=m1` while the pending
overlay held `(2, 'm2')` — and in that run the durable row had
already advanced to `(2, 'm2')` by the time the probe re-read
it, i.e. the stale read was the intermediate rev-2/`m1` write
landing first. The other 19 runs read `m2` because the durable
row was still `None` or rev-1/`m1` (pending served) or already
rev-2/`m2`.

No guard, cap, or policy line was weakened: no production file
was touched, no card law changed (the edit-vs-supersede law,
the revision fencing, the restart-restore contract are all
untouched), the picklist floor is untouched
(`picklist.py:825` contradicting-artist floor is deliberate
owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain a behaviour decision
for the owner). No test deleted; no assertion weakened — the
test still proves a failed edit falls back to a fresh send with
exactly one durable record, at the fresh message id `m2`. No
sleep anywhere in the fix.

Worktree `~/workspace/nomorals-2.0-gc-s249`, base `4be597aa`
(slice 248 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s249/tmp`.
All probes ran with isolated `HOME`/`NM_HOME`; plain runs used
the real home (leaks moved, not deleted — see Real-home note),
isolated runs used scratch `HOME`/`NM_HOME`.

## Triage — cluster H on pristine base

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| H | **CardStore.save flake ×1** | `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send` | `AssertionError: 'm1' != 'm2'` at `test_living_chat_p2.py:321` (`assertEqual(back.message_id, "m2")`) | Two rev-2 saves, fire-and-forget: `_apply_revision` submits rev-2/`m1`, `_deliver_now` submits rev-2/`m2`; `_read` reconciles the `_pending` overlay by revision only, so the first write landing evicts the overlay and the read serves durable `m1` | **YES — fixed (test-side flush)** |

### Why the fix is test-side, not production-side

- **The production behaviour is correct by design.** The
  fire-and-forget save exists deliberately (comment at
  `living_cards.py:365-381`): a synchronous write on the reply
  path burned the full write-lock timeout on every game move.
  The revision check stays synchronous under the lock, the
  actor applies queued writes FIFO, and the overlay serves
  read-your-writes — the live card behaviour is right, and
  changing `save`, `_read`, or the overlay's reconciliation
  would alter live card behaviour for every surface.
- **The test is the only place that needs durability
  synchronously.** It asserts on the durable row immediately
  after the revise, i.e. it needs the submitted writes to have
  landed — which is exactly what `Database.drain()` is
  documented for (`db.py:1229-1241`: "The test seam +
  graceful-shutdown helper for `submit`: a caller that
  submitted fire-and-forget writes and then needs them durable
  (a test asserting the row landed, a shutdown flushing before
  exit) calls drain()"). Using that existing seam from the test
  is a test-side fix, not a production change and not a
  production-only-for-tests knob (no production code was added
  or changed at all).
- **Deliberately NOT done:** no change to `CardStore.save`,
  `_read`, or `_pending` (in particular no content-based
  reconciliation — that would be a production behaviour change
  to the overlay); no `time.sleep`; no retrying assertion (the
  flush is deterministic, not a timing loop); no weakening of
  the `m2` assertion; no picklist-floor change; no change to
  the failure ledger or the dead-link guard; no test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_h.py` (20 identical publish → failed-edit → revise flows, isolated home) | 1/20 reads `back.message_id=m1` at the assert point; in that run pending held `(2, 'm2')` while the durable row was already `(2, 'm2')` on re-read — the intermediate rev-2/`m1` write had landed first and evicted the overlay, exactly the `_read :429` mechanism |
| `probe_h.py` drain check (same 20 runs) | `db.drain(timeout=5.0)` returns `True` 20/20; after drain `back.message_id=m2` and durable `(2, 'm2')` 20/20 — the seam closes the race deterministically |
| alone reproductions (plain) | target fails 1/10 with the batch symptom (`'m1' != 'm2'` at `:321`) |
| alone reproductions (isolated) | target fails 1/10 with the identical symptom — ledger-independent, timing, not environment |
| picklist batch on pristine base | 450:450/0/0 — the flake did not fire in this one batch (a ~1-in-10 flake need not fire in any single batch); before rate rests on the alone runs + probe |

## Fix

One file (`tests/test_living_chat_p2.py`, 23 insertions /
0 deletions). No production file touched. No limit, cap, or
behaviour changed. No test deleted.

- **Synchronous flush before the durable read (test only).**
  `test_failed_edit_falls_back_to_a_fresh_send` now calls
  `self.store._db.drain(timeout=5.0)` — asserting it returns
  `True` ("card writes did not land") — between the revise and
  `self.store.get("c0ffee42")`. The comment on the flush pins
  the race to its lines (`living_cards.py:382-385`,
  `:832`, `:927`, `:429`) and the seam (`db.py:1229`), and
  states what is not done (no sleep, no weakened assertion).
  The assertions themselves are byte-identical:
  `revised.message_id == "m2"`, 2 sends, durable record at
  `m2`.

Not done: no production change, no `CardStore` / `_read` /
`_pending` change, no sleep, no retry loop, no picklist-floor
change, no change to the failure ledger or the dead-link guard.

## Before / after

### Target test (alone)

| | before plain | before isolated | after plain | after isolated |
|---|---|---|---|---|
| `test_failed_edit_falls_back_to_a_fresh_send` | **9 / 10** (r2 fails `'m1' != 'm2'`) | **9 / 10** (r6 fails identically) | **10 / 10** | **5 / 5** |

Before flake rate, pytest-alone: **2 failures in 20 runs**
(1/10 plain + 1/10 isolated); probe loop on base: 1/20.
After: **0 failures in 15 runs** (10 plain + 5 isolated).
`runs/alone_h_before_plain_r1..10_*` /
`runs/alone_h_before_iso_r1..10_*` /
`runs/alone_h_after_plain_r1..10_*` /
`runs/alone_h_after_iso_r1..5_*`.

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_living_chat_p2.py`), the base blob
restored over the worktree copy via
`git show 4be597aa:tests/test_living_chat_p2.py` (no stash),
and the target re-run — **the flake fires again at run 4 with
the identical failure text** (`'m1' != 'm2'` at
`test_living_chat_p2.py:321`, `runs/alone_h_negctrl_r4.*`).
The fixed file was then restored from the scratch copy;
`diff` of the restored file vs its saved copy empty and
`git diff --stat` back to exactly the fix (1 file, 23
insertions / 0 deletions). The drain is what flips the test.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_living_chat_p2.py` (33 tests, none added/removed) | 33/33 modulo the flake (target 9/10 plain, 9/10 isolated alone) | **33 / 33 (exit 0)** plain and isolated |

### Picklist-exercising files in full (20 files)

| | before (pristine base) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 450 / 0 / 0 | **450 / 0 / 0** | **450 / 0 / 0** | **450 / 0 / 0** |
| failure-set diff vs before | — | **empty** | **empty** | **empty** |

Times: before 379.5 s; after1 340.5 s, after2 341.9 s,
after3 347.5 s. The batch was already green on base (the
flake fired in none of this slice's before batch and in none
of the 3 after batches); the change introduces no new failure.
The digest time-of-day flake did not appear in any run this
slice: all four batches ran after 06:00 UTC (before batch
started 07:16 UTC), so
`test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
passes throughout, as slices 244–248 documented it does after
the hour.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (base blob) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the failset header path differs) |

The before run here is a true base-blob run (file restored via
`git show 4be597aa:…`, run, fix restored — see negative
control), not the fixed-tree equivalence prior slices used.
Times: before 280.0 s, after 333.6 s. The 5 remaining failures
are the triage leftovers, unchanged: camel ×1
(`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 248 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 248's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 248's isolated after set |

Plain run: ~17m56s (1075.662 s), single attempt, completed
cleanly. Isolated run: **three attempts, two killed by a disk
quota, one clean** — see the quota incident below; the
completed run took ~19m35s (1174.654 s). No test flips in
either direction — expected: the touched file is not in the
social 49 and no production code changed. The 2 failures are
the same G ×2 `cryptography`-missing pair:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

**Disk-quota incident (infra, not the slice).** The isolated
social run died three times before completing:
- Attempt 1 (`runs/social_after_iso_attempt1_partial.txt`):
  killed ~12.5 min in at ~34% with `Fatal Python error: Bus
  error`, no summary, no junitxml.
- Attempt 2 (`runs/social_after_iso_attempt2_partial.txt`,
  same home dirs reused): killed ~6 min in at ~20% with the
  same Bus error.
- Attempt 3 (`runs/social_after_iso2_attempt3_partial.txt`,
  fresh home dirs): the run itself completed, but pytest died
  in `pytest_sessionfinish` writing the junitxml —
  `OSError: [Errno 122] Disk quota exceeded:
  '.../runs/social_after_iso2.xml'` — and the terminal flush
  hit the same error, so the log's dot progress stops at ~20%
  (output lost, not tests unrun).

  The quota is a user/project quota on `/home/hatch`, not
  filesystem free space (`df` showed 46 G free throughout):
  `~/workspace/cap-sweep-scratch` alone holds 44 G across all
  slices. The Bus errors fit the same cause — a memory-mapped
  SQLite write that cannot grow the file under quota raises
  SIGBUS. Fix applied (this slice's own scratch only): the
  disposable pytest `TMPDIR` leftovers under `s249/tmp`
  (~414 M, 141 per-test dirs; `runs/` evidence kept) and the
  two dirty isolated homes from attempts 1–2 were removed
  (`s249/` 418 M → 1.7 M); a write probe then succeeded.
  Attempt 4 (fresh tag `after_iso3`, fresh homes) completed
  cleanly at 1038:1035/2/1. The quota itself is now at the
  edge for the whole sweep — the next slices will hit it again
  unless old scratch is reclaimed; that is a coordinator call,
  not this slice's (no other slice's files were touched).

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

Plain 193.9 s, isolated 180.9 s, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_living_chat_p2.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix adds a drain call
and comments — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-pinned. Its state: **2/2 at base and
after** (run together with `test_stale_numbers.py`: 9/9 after
the census re-pin below).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s249/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s249/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s249/tmp`.

- Exit code: **0**, single attempt, ~3m49s (229.463 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–248. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s249/doctor.log`.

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
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s249/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 609,
slice 248 left it at 607) grew by the suite's own recordings
from the required plain runs (synthetic `*.test` URLs from the
picklist batch, the YouTube fixture URL, archive.org, Boomplay
entries), left in place.

## Census

Regen **was** required: the fix adds 4 non-blank, non-comment
code lines (`db = self.store._db`, the `if`, the `drain` call,
the message line — the 19 comment lines do not count), so
`total_lines` moved 2,264,239 → **2,264,243** and
`test_stale_numbers.py` failed on the old pin before the
re-pin (`'2,264,243 non-blank' not found`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py` (the
test's own counting method); README.md 3 spots + 
`docs/SUITE_RUNTIME.md` updated in the same commit (measured
date 2026-12-21 → 2026-12-22, branch
`feat/games-classes-improve-slice247` →
`feat/games-classes-improve-slice249`); no `.py` file was
added or removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (it was 7/7 at base
too, on the old pin). Final counts: total lines **2,264,243**,
test functions **53,335**, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,370, `nomorals/` files 3,280.
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- **The 51 is now fully closed, including the flake.** Slice
  242's triage clusters, and the slice that fixed each:
  - A ×15 deadthings store-dir drift — **slice 242**
  - A2 ×1 deadthings fake-signature drift — **slice 242**
  - B ×11 shared-ledger `_silent()` pin — **slice 243**
  - C ×9 download-scenarios delivery stall — **slice 244**
  - D ×5 preview-never-deliverable — **slice 245**
  - E ×4 styled-header pins — **slice 246**
  - F ×4 surface-laws — **slice 247**
  - G ×2 living-chat-p2 — **slice 248**
  - H ×1 CardStore.save flake — **slice 249 (this slice)**
  - Total: 16 + 11 + 9 + 5 + 4 + 4 + 2 = **51/51**, plus the
    H flake that rode along with them. The 20-file picklist
    batch is fully green (450:450/0/0 in all 3 after runs,
    and on the pristine-base before run too). The picklist
    floor's ambiguous shapes (bare-title reposts, covers by a
    different artist) remain a behaviour decision for the owner
    — untouched by this slice or any slice in the 242–249 run.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope — it did not fire this
  slice (all batches ran after 06:00 UTC).
- **The demonstrator header pin** (from slice 247's
  leftovers):
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only): cluster E styled-header drift, same
  family as slices 245/246's pins, but NOT one of the batch's
  cluster-E failures — the demonstrator file is not among the 20
  picklist files. Left deliberately; fixing it belongs with
  cluster E (or its own slice), not silently folded into this
  one.
- **Observed in earlier slices, not this slice's scope**
  (carried from slice 247): the delivery-celebration
  lambda-arity DEBUG line (`_celebrate_delivery` lambda missing
  `media_ref`) and the `play_download_jobs` schema drift
  (`no column named requester` / `no such table`). Neither was
  re-observed here; recorded for a later slice.
- **Disk quota on this cell is at the edge** (see the social
  isolated incident above): `~/workspace/cap-sweep-scratch`
  holds 44 G across all slices while `df` still shows 46 G
  free — the limit is a user/project quota, and it killed three
  isolated-social attempts (two SIGBUS, one EDQUOT on the
  junitxml write) before this slice freed ~416 M of its own
  disposable `TMPDIR` leftovers. The next slices will hit it
  again unless old scratch is reclaimed — a coordinator call.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_living_chat_p2.py` — `drain()` flush before the
  durable read in `test_failed_edit_falls_back_to_a_fresh_send`
  + race-pinning comment (23 insertions / 0 deletions).
- `README.md` + `docs/SUITE_RUNTIME.md` — census re-pin:
  total lines 2,264,239 → 2,264,243, measured date/branch to
  2026-12-22 / `feat/games-classes-improve-slice249`.
- `docs/CAPS_SWEEP_SLICE249.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s249/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (picklist before + after ×3 + target alone before
  plain ×10 / iso ×10 + target alone after plain ×10 / iso ×5
  + negctrl ×4 + p2 after plain/iso + commerce before/after +
  stale/clock after + stale/clock after regen + social plain +
  isolated (attempts 1–2 partial, attempt 3 partial, attempt 4
  clean as `social_after_iso3`) + neighbours plain + isolated
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base + after outputs), `doctor.log`,
  `iso_home_*` / `iso_nmhome_*` (isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_living_chat_p2.py`
  (negative-control restore source),
  `probe_h.py` / `probe_h.txt` (pristine-base race pin +
  drain verdict, 20 runs),
  `tmp/` (pytest TMPDIR — emptied of per-test leftovers
  mid-slice to clear the disk quota; re-accumulated since
  only by the runs after the cleanup).
