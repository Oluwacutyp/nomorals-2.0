# Caps sweep — slice 243: fix the shared-ledger `_silent()` pin ×11 in test_media_picklist_failures.py (11/11)

## What this slice did

Fixes cluster B from slice 242's triage — the 11 failures in
`tests/test_media_picklist_failures.py` — all 11 green, the file fully
green (11/11), the 20-file picklist batch now 450:426/24/0 (was
450:415/35/0), failset diff exactly the 11 fixed, in all 3 after
batches. The root cause is proven on pristine base before any edit:

- **`_silent()` asserts the SHARED real-home failure ledger is empty.**
  Every test in the file pins that the picklist helpers record no
  failure, and `_silent()` reads the shared media ledger
  (`nomorals/media/failures.py`), which loads once per process from
  `$NM_HOME/failures/media.json` (default `~/.nomorals`). The real
  home in this cell holds 7 entries — all `dj_live._wait_track`,
  `Empty`, recorded by the suite itself — so in a plain run the first
  `_ensure_loaded()` fills the in-memory ring from the real home and
  every `_silent()` call fails (`Left contains 7 more items, first
  extra item: Failure(..., site='dj_live._wait_track', ...)`). In an
  isolated run (`NM_HOME` at a fresh scratch dir) the store is empty
  and all 11 pass. Reproduced alone on pristine base: plain 11/11
  fail, isolated 11/11 pass (`runs/mpf_before_plain.*` /
  `mpf_before_iso.*`), and one failure alone plain fails with the
  batch symptom (`runs/mpf_one_before_plain.txt`).
- **The fix is test-side only:** an autouse `_isolated_home` fixture
  points `NM_HOME` at a scratch home per test and resets the ledger's
  in-memory state (`_ledger.clear()`, `_total = 0`, `_loaded = False`)
  before every test — the exact seam `test_media_motion_studio_core_failures.py`
  already uses for this same `media` ledger — so each test starts from
  an empty ledger and `_silent()` still proves exactly what it always
  meant: this file's own runs record nothing. Teardown re-points
  `NM_HOME` at the isolated home inside a fresh
  `pytest.MonkeyPatch.context()` before `clear_failures()` (slice 184):
  fixture teardown runs before `monkeypatch` undoes the env, so a
  bare clear could otherwise resolve the store to the real home.
  Verified: the real-home `failures/media.json` is byte-unchanged
  (total 7, 7 entries) at the end of the slice — no teardown ever
  touched it.

No guard, cap, or policy line was weakened; no picklist floor
semantics touched (slice 242's note stands: `picklist.py:825`
contradicting-artist floor is deliberate owner-reported protection;
bare-title-repost / cover-by-different-artist shapes remain an owner
behaviour decision); no production code touched; no test deleted; no
assertion weakened — `_silent()` is unchanged, it now reads an
isolated ledger instead of the shared real-home one.

Worktree `~/workspace/nomorals-2.0-gc-s243`, base `8e14d893`
(slice 242 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s243/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — cluster B on pristine base

The shape matches slice 242's record exactly, so no re-triage was
needed: the file alone plain fails 11/11, isolated passes 11/11,
and the single-test plain reproduction shows the 7 real-home
`dj_live._wait_track` entries. The picklist batch on pristine base
is 450:415/35/0 with a failset identical to slice 242's after3 (35)
— i.e. this slice's base already contains slice 242's A+A2 fix, and
the 11 cluster-B tests are the only `test_media_picklist_failures`
members of the 35.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| B | **shared-ledger `_silent()` pin ×11** | `test_media_picklist_failures.py` ×11 (every test in the file) | `assert mf.recent_failures() == []` fails; left contains 7 `dj_live._wait_track` / `Empty` entries | `_silent()` reads the SHARED media ledger, loaded once per process from the real home (`$NM_HOME/failures/media.json`); the real home in this cell is non-empty (suite's own recordings). In-process ring + persisted store agree — the ledger is doing its job; the test just never isolated it | **YES — fixed, 11/11** |

### Why the fix is test-side, not production-side

- The ledger honours its seam (`nomorals/core/failure_store.py`
  `home_dir()`: `NM_HOME` first, else `~/.nomorals`, resolved fresh
  on every operation) — proven by the isolated 11/11 pass on pristine
  base. No production behaviour is wrong: the ledger records real
  failures and persists them, and the picklist helpers genuinely
  record nothing (the isolated runs prove it — `_silent()` passes
  against an empty ledger that the file's own runs could have
  written to).
- The precedent is in-tree and shares this exact ledger:
  `test_media_motion_studio_core_failures.py` (`_isolated_home`:
  `monkeypatch.setenv("NM_HOME", ...)`, `led._ledger.clear()`,
  `led._total = 0`, `led._loaded = False`, same on teardown). This
  slice copies that seam and adds the slice-184 teardown re-point,
  since this file's fixture calls `clear_failures()` (a disk touch)
  in teardown while the motion-studio file only resets memory.
- The alternative — clearing the real-home ledger before the run —
  would destroy suite recordings and would fail again the moment any
  other test recorded a media failure in the same process. Isolation
  is the cause-level fix.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `mpf` alone plain | 11/11 fail, every failure the `_silent()` assertion with the 7 `dj_live._wait_track` entries |
| `mpf` alone isolated | 11/11 pass, exit 0 |
| `test_109_get_failure_is_none` alone plain | exit 1, `Left contains 7 more items, first extra item: Failure(ts=..., site='dj_live._wait_track', exc_type='Empty', message='')` |
| real-home `failures/media.json` at slice start | total 7, 7 entries, all `dj_live._wait_track` / `Empty` |

## Fix

Test-only, `tests/test_media_picklist_failures.py`
(33 insertions / 0 deletions, 1 file). No production file touched.
No limit, cap, or behaviour changed. No test deleted.

- **Autouse `_isolated_home` fixture** (new, after the imports):
  `monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))`, then
  `mf._ledger.clear()`, `mf._total = 0`, `mf._loaded = False` — so
  the next `recent_failures()` loads from the empty isolated store.
  Teardown: inside a fresh `pytest.MonkeyPatch.context()` that
  re-points `NM_HOME` at the same isolated home, `mf.clear_failures()`
  (deletes the isolated store file, resets the ring and count), then
  the in-memory reset again (`_loaded = False`, so a later test in
  another file in the same process reloads from wherever its own
  `NM_HOME` points — fresh-process semantics).
- **Module docstring**: a "Ledger isolation (slice 243)" paragraph
  recording why the fixture exists, the 7-entry real-home evidence,
  and the slice-184 teardown rule. The `_silent()` assertion itself
  is untouched.
- **Import order**: `import pytest` sits after the stdlib
  `from unittest import mock` (ruff I001 caught the first placement
  and it was fixed in-slice; see Ruff).

Not done: no production change, no failure-ledger or dead-link-guard
change, no picklist-floor change, no change to `failures.py` or
`failure_store.py`, no change to what `_silent()` asserts.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 11 fixed tests pass alone in all 3 after-runs in both modes
(66/66; `runs/tgt_after_plain_r1..3_*` / `runs/tgt_after_iso_r1..3_*`).
Before, each failed alone plain with the batch symptom and passed
alone isolated.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 11 | 11 / 11 | **11 / 11, 11 / 11, 11 / 11** | **11 / 11, 11 / 11, 11 / 11** |
| full file | 0 / 11 (exit 1) | 11 / 11 (exit 0) | **11 / 11 (exit 0 ×3)** | **11 / 11 (exit 0 ×3)** |

Negative control: the fixed file was copied to scratch, the base
blob restored over the worktree copy via
`git show 8e14d893:tests/test_media_picklist_failures.py` (no
stash), the file re-run — **all 11 fail again with the identical
failset** (`runs/mpf_negctrl.xml`, diff vs
`runs/mpf_before_plain.xml` failset empty). The fixed file was then
restored from the scratch copy; `diff` of the restored file vs the
saved copy empty and `git diff --stat` back to exactly the fix
(1 file, 33 insertions / 0 deletions). The fixture is what flips
the tests.

### Touched file in full

| File | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `tests/test_media_picklist_failures.py` (11 tests, none added/removed) | 0 / 11 / 0 (plain) | **11 / 0 / 0** | **11 / 0 / 0** | **11 / 0 / 0** |

The file is now fully green. The failset diff against before is
exactly the 11 fixed tests; no other flip.

### Picklist-exercising files in full (20 files)

| | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 415 / 35 / 0 | **426 / 24 / 0** | **426 / 24 / 0** | **426 / 24 / 0** |
| failure-set diff vs before | — | exactly the 11 fixed | exactly the 11 fixed | exactly the 11 fixed |

Batch times: before 392.3s, after1 323.2s, after2 312.4s,
after3 312.7s. No CardStore.save flake in any after batch — the
one-off slice 239/242 saw (`test_failed_edit_falls_back_to_a_fresh_send`)
did not appear in any of the 3 after runs here, so there is nothing
to re-run or report for it this slice; it remains open as a known
flake for a later slice.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1, matplotlib ×1, pass91 ×3 (pandas ×2, health-loop ×1 —
all env gaps, no installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 242 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 242's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 242's isolated after set |

Plain run: ~18m20s (1100.2s), isolated run: ~20m39s (1238.9s),
single attempt each, both completed cleanly. No test flips in either
direction — expected: this slice touches no production code and no
social-set file.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before plain | before isolated | after plain | after isolated |
|---|---|---|---|---|
| collected | 250 | 250 | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | 249 / 0 / 1 | **249 / 0 / 1 — identical** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: `http_403`) | same | same | same |

No live-test flake on any run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_media_picklist_failures.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice. One finding was caught and
fixed in-slice: the first placement of `import pytest` above the
stdlib import tripped I001 (unsorted import block); moving it after
`from unittest import mock` clears it.

## Clock ratchet

No clock reads added or removed — the fix adds a fixture, resets
ledger memory, and adds comments — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after**
(run together with `test_stale_numbers.py`: 9/9, exit 0).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s243/nm_home_doctor`, absolute paths; `HOME` also isolated to
`.../s243/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s243/tmp`.

- Exit code: **0**, single attempt, ~5m03s (302.7s), captured
  directly from the foreground run. (One false start: the first
  invocation exported the isolated `HOME` before resolving
  `~/.venv-s10`, so the venv path resolved under the isolated home
  — exit 127, no doctor run; re-run with the absolute venv path.)
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–242. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s243/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s243/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. The real-home media ledger
itself (`~/.nomorals/failures/media.json`) is byte-unchanged by
this slice (total 7, 7 entries, all `dj_live._wait_track`) —
the fixture's teardown clears went to the isolated homes, never
the real home, which is the point of the slice-184 re-point.

## Census

Regen was required: the fix adds 29 non-blank, non-comment lines
(the fixture + `import pytest` + docstring lines the counter
counts), so total lines moved 2,264,135 → **2,264,164**. Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after. Direct measurement:
total lines **2,264,164**, test functions **53,335**, test files
2,561, total files 5,868, `nomorals/` lines 1,472,367,
`nomorals/` files 3,280 — everything else identical to slice 242's
documented numbers. `tests/test_no_direct_clock.py` **2/2** at base
and after.

## Leftovers

- **The remaining 24 picklist-file failures** (clusters C–G from
  slice 242's triage): C ×9 (download-scenarios delivery stall;
  needs the first-attempt failure point pinned), D ×5
  (preview-never-deliverable), E ×4 (styled-header pins), F ×4
  (surface-laws), G ×2 (living-chat-p2 — TestCardHost
  supersede-never-edits + TestRenderForms update-form pin). Cluster
  C is the next-largest fixable cluster. The picklist floor's
  ambiguous shapes (bare-title reposts, covers by a different
  artist) remain a behaviour decision for the owner — untouched
  by this slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1 (chart-deterministic env
  gap — matplotlib missing, no installs), matplotlib ×1 (env gap),
  pass91 ×3 (pandas ×2 env gap, health-loop ×1 — slice 236 proved
  the health-loop test is the same pandas env gap). All five are
  env gaps in this cell.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- The one-off `test_failed_edit_falls_back_to_a_fresh_send` flake
  (async fire-and-forget `CardStore.save` race, cluster H) did not
  appear in any run this slice but is still open; a
  synchronous-flush or retrying assertion in that test would be
  the fix, not anything in this slice's scope.

## Files changed

- `tests/test_media_picklist_failures.py` — autouse
  `_isolated_home` fixture (per-test isolated `NM_HOME` + ledger
  in-memory reset, slice-184 teardown re-point) + ledger-isolation
  docstring paragraph + `import pytest` (33 insertions / 0 deletions).
- `README.md` — census re-pin (total lines 2,264,135 → 2,264,164;
  measured branch slice241 → slice243), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers + branch),
  2 spots.
- `docs/CAPS_SWEEP_SLICE243.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s243/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_targets.sh` (repeat runners), `runs/`
  (picklist before + after ×3 + mpf before plain/iso + one-test
  plain + mpf after plain/iso ×3 + targets alone plain/iso ×3
  (tgt_after_plain/iso_r1..r3) + negctrl + commerce before/after +
  stale/clock after + social plain + isolated + neighbours
  before/after plain + isolated `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`,
  `iso_home_*` / `iso_nmhome_*` (isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_media_picklist_failures.py`
  (negative-control restore source),
  `tmp/` (pytest TMPDIR).
