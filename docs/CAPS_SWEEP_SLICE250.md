# Caps sweep — slice 250: fix the demonstrator header pin, the last E-family item

## What this slice did

Fixes the carried leftover from slices 244–248 — the final assertion of
`tests/test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`
— the 5th E-family item. Slice 246 proved it is NOT one of the batch's
E failures (the file is not among the 20 picklist files); it is the
same styled-header drift one file over: the test pins the pre-card
plain header (`Devon music engine 💥`) and the fullwidth song
(`Ｓｏｎｇ`), while production delivers the designed music card
(fancy-font header, script song/artist). The target passes alone
**3/3 plain and 3/3 isolated** after (before: 0/2, failing alone in
both modes), the full demonstrator file is 3/3 in both modes, and the
20-file picklist batch stays **450:450/0/0 in all 3 after runs** (and
on the pristine-base before run too).

**The failure, pinned to a line.** On pristine base the test fails
alone, plain and isolated, at `test_play_progress_demonstrator.py:243`:
`assert "Devon music engine 💥" in caption` — the live caption's
header line is `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`. Every earlier
assertion in the test already passes on base (measured 25% progress
from both sources, the source-2 switch said out loud, `8.0 KB / 8.0
KB` shown, stage order downloading → verifying → uploading, ack
deleted `["m1"]`) — the ONLY failing assertion is the final caption
block, and within it the plain header pin (line 243) and the
fullwidth-song pin (line 244, which would fail next); the
`startswith("✦")`, `Powered by peacethefirst`, and `deletes == ["m1"]`
pins already pass. It is genuinely a stale plain-header pin against
the live styled render — not a render regression, not a stage-order
issue, not an honest-retry assertion.

No guard, cap, or policy line was weakened: no production file was
touched, no card law changed, the picklist floor is untouched
(`picklist.py:825` contradicting-artist floor is deliberate
owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain a behaviour decision for the
owner). No test deleted; no assertion weakened — the two pins that
asserted a shape production deliberately no longer produces (the
pre-card plain header, the fullwidth song) are re-pinned to the
current contract, not loosened.

Worktree `~/workspace/nomorals-2.0-gc-s250`, base `cd93aaa4`
(slice 249 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s250/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — the demonstrator pin on pristine base

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| E5 | **demonstrator header pin ×1** | `test_play_progress_demonstrator.py` `test_song_journey_shows_measured_stages_and_honest_retry` | `assert 'Devon music engine 💥' in '✦•┈๑⋅⋯ ⋯⋅๑┈•✦\n💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥\n…'` at `:243` | The two caption pins are the pre-card plain header / fullwidth song; production delivers the designed card (fancy header, script song/artist, hint lines) | **YES — fixed (test pin)** |

### Why the fix is test-side, not production-side

- **The pin is stale, not production.** The designed card is the
  current contract (owner correction 2026-11-30, same card slices
  245/246 re-pinned for FEAR/NF and the background/pick-buttons
  pins); the test pins the pre-card caption. Re-pinning the two
  literals to the live card keeps the test pinning the exact
  delivered copy — the substring assertions prove it byte-for-byte.
- **Deliberately NOT done:** no change to `render_music_caption`
  or the card design, no change to `_play_download_bg` or the
  delivery's hint lines, no picklist-floor change, no change to
  the failure ledger or the dead-link guard, no test deleted, no
  change to the stage-order / progress / honest-retry assertions
  (they already pass on base).

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_demo.py` — the demonstrator journey (fallthrough shape, isolated) | `job.result["sent"]` True, 1 file, `deletes == ["m1"]`; the live caption is the designed card: fancy-font header `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`, script song `♪ 𝒮ℴ𝓃ℊ ♫`, script artist `🎤 𝒜`, plus the delivery's blank line + Versions/Lyrics/Save hint lines before `Powered by peacethefirst` |
| glyph check | Live header codepoints identical to slice 245's `_FEAR_LINE` header and slice 246's E1 header; song `𝒮ℴ𝓃ℊ` = U+1D4AE/U+2134/U+1D4C3/U+210A, artist `𝒜` = U+1D49C — the same codepoints slice 246 dumped |
| live caption vs `render_music_caption("Song", "A")` | Card body identical; the live caption adds `\n\n🎛 Versions…\n📜 Lyrics…\n💾 Save…` before the card's final `Powered by peacethefirst` line (the diff is exactly those hint lines) |
| earlier assertions on base | 25% edits: 2 (one per source), source 2 said, `8.0 KB / 8.0 KB` shown — all pass; the failure is the caption block alone |
| alone reproductions (plain) | fails alone plain with the `:243` symptom |
| alone reproductions (isolated) | fails alone isolated with the identical symptom — ledger-independent |

## Fix

One file (`tests/test_play_progress_demonstrator.py`, 12 insertions /
2 deletions). No production file touched. No limit, cap, or behaviour
changed. No test deleted.

- **`_CARD_HEADER` / `_CARD_SONG` added + two pins re-pinned (test
  pin).** The literals are the live render, extracted
  byte-for-byte by `probe_demo.py` and written into the test by
  `apply_fix.py` (which parses the probe's caption repr — the
  glyphs were never typed from memory), with a comment citing
  slices 245/246's shape and the probe. The assertions become
  `assert _CARD_HEADER in caption` and `assert _CARD_SONG in
  caption`; every other assertion in the test is byte-identical.
  Verified byte-for-byte: the module literals `==` the
  probe-extracted live caption lines (checked by an independent
  script after the edit).

Not done: no production change, no card-design change, no
`_play_download_bg` change, no picklist-floor change, no change
to the failure ledger or the dead-link guard.

## Before / after

### Target test (alone, 3 runs each, plain and isolated)

The target passes alone in all 3 after-runs in both modes (6/6;
`runs/alone_demo_after_plain_r1..3_*` /
`runs/alone_demo_after_iso_r1..3_*`). Before, it failed alone plain
and isolated with the `:243` symptom.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 1 | 0 / 1 | **1 / 1, 1 / 1, 1 / 1** | **1 / 1, 1 / 1, 1 / 1** |
| full file (3 tests) | 2 / 3 (1 fail) | 2 / 3 (1 fail) | **3 / 3 (exit 0)** plain | **3 / 3 (exit 0)** isolated |

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_play_progress_demonstrator.py`), the base blob
restored over the worktree copy via
`git show cd93aaa4:tests/test_play_progress_demonstrator.py` (no
stash), and the target re-run — **it fails again with the identical
failset** (`runs/alone_demo_negctrl.*`, 1 failure, same `:243`
assertion text) **and identical failure text** (modulo tmp paths).
The fixed file was then restored from the scratch copy; `diff` of
the restored file vs its saved copy empty and `git diff --stat`
back to exactly the fix (1 file, 12 insertions / 2 deletions).
The header pins are what flip the test.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_play_progress_demonstrator.py` (3 tests, none added/removed) | 2 / 3 plain (1 fail) | **3 / 3 (exit 0)** plain and isolated |

### Picklist-exercising files in full (20 files)

| | before (pristine base, base blob) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 450 / 0 / 0 | **450 / 0 / 0** | **450 / 0 / 0** | **450 / 0 / 0** |
| failure-set diff vs before | — | **empty** | **empty** | **empty** |

Times: before 371.4 s; after1 335.4 s, after2 333.0 s,
after3 329.9 s. The batch was already green on base; the change
introduces no new failure. The digest time-of-day flake did not
appear in any run this slice: all four batches ran after 06:00 UTC
(before batch started 09:22 UTC), so
`test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
passes throughout, as slices 244–249 documented it does after
the hour.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (base blob) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

Times: before 314.1 s, after 345.9 s. The before run here is a
true base-blob run (file restored via
`git show cd93aaa4:…`, run, fix restored — see negative control),
not the fixed-tree equivalence prior slices used. The 5 remaining
failures are the triage leftovers, unchanged: camel ×1
(`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 249 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1034 / 3 / 1 (+0 errors)** | **1034 / 3 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **G ×2 + one new flake** (see below) | **identical to plain after** |

Plain run: ~17m20s (1040.249 s), isolated run: ~19m36s
(1176.395 s), single attempt each, both completed cleanly. The 2
crypto failures are the same G ×2 pair as every slice since 246:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

**The one new failure is a pre-existing time-of-day flake, not a
regression from this slice** (the touched file is not in the
social 49 and no production code changed):
`tests.test_content_pipeline::test_optimal_windows_fallback_without_data`
fails in BOTH social runs with the identical text —
`assert (windows[0].weekday(), windows[0].hour) == FALLBACK_WINDOWS[0]`,
got `(1, 18) == (1, 9)` — and fails alone plain and isolated too
(`runs/alone_optwin_plain.*`, `runs/alone_optwin_iso.*`). The
mechanism is pinned to the line: `optimal_windows`
(`content_pipeline.py:220-236`) takes the fallback list
`[(1,9),(1,18),(2,9)]`, rolls each to its next future occurrence,
and **sorts** — the test asserts the sorted-first window is still
`FALLBACK_WINDOWS[0]` = Tuesday 09:00, which is only true while
Tuesday 09:00 is still in the future. These runs landed on
**Tuesday 2026-12-22 after 09:00 UTC** (plain 09:57, isolated
10:15, alone 10:35), so Tuesday 09:00 rolled to next week and
Tuesday 18:00 sorted first. Slice 249's runs were on Monday
2026-12-21, when next-Tuesday 09:00 is still the earliest of the
three — which is why it passed there. It passes again on any
non-Tuesday, or on a Tuesday before 09:00 local. Not this slice's
scope (the demonstrator pin is the whole task); recorded as a
leftover below.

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

Plain 184.1 s, isolated 181.7 s, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_play_progress_demonstrator.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix re-pins two caption
literals and adds comments — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (run together with `test_stale_numbers.py`: 9/9,
exit 0 after the census re-pin).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s250/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s250/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s250/tmp`.

- Exit code: **0**, single attempt, ~3m53s (233.098 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–249. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s250/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s250/realhome_leaked/`. No probe
pollution: every probe ran with isolated `NM_HOME`.

Two real-home differences remain in the final file-list diff,
both recorded honestly rather than papered over:

- `~/.nomorals/shared/claims.db-shm` + `claims.db-wal` (new
  sidecars of the pre-existing `claims.db`, 185 KB wal) —
  transient SQLite state from the plain runs, left in place
  deliberately: moving a live WAL could lose uncheckpointed
  writes; SQLite checkpoints and removes them itself.
- `~/.nomorals/failures/agents.partner.json` is GONE: present
  in the before snapshot, absent already in the after snapshot
  (i.e. removed during the required plain runs, by the suite
  itself — a partner-failure ledger test; the `.tmp-*`
  siblings and the `.lock` remain). I did not delete it and
  there is no copy to restore from (the snapshot is a file
  list, not content); the ledger is re-created by the failure
  recorder on next use. Flagged here for the coordinator, not
  silently absorbed.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 611,
slice 249 left it at 609) grew by the suite's own recordings
from the required plain runs (synthetic `*.test` URLs from the
picklist batch, the YouTube fixture URL, archive.org, Boomplay
entries), left in place.

## Census

Regen was required: the fix adds 2 non-blank, non-comment code
lines (the two `_CARD_*` constant assignments — the 8 comment
lines do not count), so `total_lines` moved 2,264,243 →
**2,264,245** and `test_stale_numbers.py` failed on the old pin
before the re-pin (`TestDocNumbersDerived::test_test_and_line_counts_in_docs`).
Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py` (the
test's own counting method); README.md 3 spots +
`docs/SUITE_RUNTIME.md` updated in the same commit (branch
`feat/games-classes-improve-slice249` →
`feat/games-classes-improve-slice250`, measured date still
2026-12-22); no `.py` file was added or removed between regen
and commit. `tests/test_stale_numbers.py` **7/7** after (it was
6/7 at base on the old pin, the one failure being the census
pin itself). Final counts: total lines **2,264,245**, test
functions **53,335** (unchanged), test files 2,561 (unchanged),
total files 5,868 (unchanged), `nomorals/` lines 1,472,370
(unchanged), `nomorals/` files 3,280 (unchanged).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- **The 51 is fully closed and the E family is now fully closed
  too.** Slices 242–249 fixed 51/51 picklist-file failures plus
  the cluster H flake; this slice fixes the 5th E-family item
  (the demonstrator pin) that slices 244–248 carried as a
  leftover. The picklist floor's ambiguous shapes (bare-title
  reposts, covers by a different artist) remain a behaviour
  decision for the owner — untouched by this slice.
- **The optimal-windows Tuesday flake**
  (`test_content_pipeline.py::test_optimal_windows_fallback_without_data`):
  fails whenever a run lands on a Tuesday after 09:00 local —
  `optimal_windows` sorts the fallback windows by next future
  occurrence, so Tuesday 18:00 beats the rolled-over Tuesday
  09:00, while the test pins `FALLBACK_WINDOWS[0]`. Pre-existing,
  not one of the 51, not this slice's scope; the fix belongs to
  the test (pin the sorted-first window, or pin `now`) or to the
  fallback ordering — a later slice's call.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope — it did not fire this
  slice (all batches ran after 06:00 UTC).
- **Observed in earlier slices, not this slice's scope**
  (carried from slice 249): the delivery-celebration
  lambda-arity DEBUG line (`_celebrate_delivery` lambda missing
  `media_ref`) and the `play_download_jobs` schema drift
  (`no column named requester` / `no such table`). Neither was
  re-observed here; recorded for a later slice.
- **Real-home `agents.partner.json` removed by the suite** during
  the required plain runs (see Real-home note) — no copy exists
  to restore; flagged for the coordinator.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice
  except the Tuesday flake above: **2 failures, 0 errors** — G ×2,
  `cryptography` missing in this cell. (No installs — do not
  install `cryptography`.)

## Files changed

- `tests/test_play_progress_demonstrator.py` — `_CARD_HEADER` /
  `_CARD_SONG` literals added from the probe-extracted live
  render + the two stale caption pins re-pinned to them
  (12 insertions / 2 deletions).
- `README.md` + `docs/SUITE_RUNTIME.md` — census re-pin:
  total lines 2,264,243 → 2,264,245, branch to
  `feat/games-classes-improve-slice250`.
- `docs/CAPS_SWEEP_SLICE250.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s250/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_alone.sh` (repeat runners),
  `runs/` (demonstrator alone before plain/iso + after plain ×3 /
  iso ×3 + file after plain/iso + negctrl + optwin alone
  plain/iso + picklist before (base blob) + after ×3 + commerce
  before (base blob) + after + social plain + isolated +
  neighbours plain + isolated + stale/clock before-regen +
  after-regen `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base + after outputs), `doctor.log`,
  `probe_demo.py` / `probe_demo.txt` (pristine-base live-render
  probe + glyph dump), `apply_fix.py` (probe-driven re-pin),
  `negctrl_fixed_test_play_progress_demonstrator.py`
  (negative-control restore source),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_diff.txt` + `realhome_leaked/` (the 6 moved files),
  `iso_home_probe` / `iso_nmhome_probe` (probe homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `tmp/` (pytest TMPDIR — cleaned of per-test leftovers at the
  end of the slice; isolated homes deleted after the runs they
  served, keeping only run logs/xml/failsets).
