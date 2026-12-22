# Caps sweep — slice 246: fix cluster E, the styled-header pins ×4

## What this slice did

Fixes cluster E from slice 242's triage — the 4 failures in
`tests/test_play_download_background.py` (×3) and
`tests/test_play_pick_buttons.py` (×1) — all 4 green, both files
fully green (22/22), the 20-file picklist batch now 450:443/7/0 in
all 3 after batches (was 450:439/11/0), the failset diff exactly
the 4 fixed. No CardStore flake fired in any after batch this
slice.

**Re-triage — cluster E is one mechanism, three surfaces.** Slice
242's record ("production now decorates output with the fancy-font
'Devon music engine' header; tests pin the old plain header") is
exactly right, and the probe verdicts below pin it to the line:
the live render is the designed music card (`render_music_caption`
+ the delivery's hint lines) with the mathematical-bold header
and script-font song/artist, while the tests pin the pre-card
plain header / fullwidth song / plain artist — and, in the
pick-buttons file, the bare final text where production now
dresses the final in the stage card before editing the ack. The
three surfaces:

- **E1 — the delivered caption ×2** (`test_play_download_background`
  `test_completed_job_sends_file_and_edits_ack`,
  `test_handler_returns_immediately_while_download_blocks`): the
  file caption asserted against `_SONG_LINE` is the old plain
  card — `💥 Devon music engine 💥`, `♪ Ｓｏｎｇ ♫`, `🎤 A`, no
  Save line. The live caption is the designed card: fancy-font
  header `💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥` (codepoints identical
  to slice 245's `_FEAR_LINE` header), script song `♪ 𝒮ℴ𝓃ℊ ♫`
  and script artist `🎤 𝒜`, plus the delivery's
  `💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save
  to this song` hint line after the Lyrics line. Probe P1 proves
  it: the live caption equals `render_music_caption("Song", "A")`
  plus the Versions/Lyrics/Save hint lines the delivery appends.
- **E2 — the sync-fallback return ×1** (`test_submit_failure_falls_back_to_synchronous_send`):
  the same stale `_SONG_LINE` asserted against the fallback's
  returned text (`text == _SONG_LINE`). Probe P2: the returned
  text is the same live card as P1, byte-for-byte.
- **E3 — the dressed plain final ×1** (`test_play_pick_buttons`
  `test_body_edits_plain_final_without_buttons`): the test asserts
  the ack edit carries the bare final
  `couldn't download “haza by corizo” — every match was blocked.`
  Probe P3: `_play_download_bg` wraps the body's final in the
  designed stage card (`render_music_stage`, header + script
  title + the plain text as the stage body) before editing the
  ack — the ack never carries the bare text. The edit is
  byte-for-byte `render_music_stage("haza by corizo", "", final)`.
  The test's law is unchanged: a plain final is still not a
  pick-list, so it still carries no keyboard (`buttons == []`).

All 4 reproduce alone, plain and isolated — ledger-independent
pure pins (the background file already carries the per-test
isolated `NM_HOME` fixture from an earlier slice; the pick-buttons
file drives `_play_download_bg` with a canned body and never
touches the ledger). No guard, cap, or policy line was weakened:
the picklist floor is untouched (`picklist.py:825`
contradicting-artist floor is deliberate owner-reported
protection; bare-title-repost / cover-by-different-artist shapes
remain an owner behaviour decision). No test deleted; no assertion
weakened — the two pins that asserted a shape production
deliberately no longer produces (the pre-card caption, the bare
final) are re-pinned to the current contract, not loosened.

**Scope check — the demonstrator header pin is NOT one of the
4.** `test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`
(cluster E family, noted in slices 244/245 as still failing and
deliberately left) is not in the picklist batch's failset — the
batch's 4 E members are exactly the 3 + 1 above, and the
demonstrator file is not among the 20 picklist files. It is a
5th E-family item outside the batch's 4, so per the brief it is
fixed nowhere here and recorded as a leftover below, not
silently folded into scope.

Worktree `~/workspace/nomorals-2.0-gc-s246`, base `3c929b3e`
(slice 245 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s246/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — cluster E on pristine base

The batch on pristine base is 450:439/11/0 (the negative-control
batch below) with a failset identical to slice 245's after (11) —
i.e. this slice's base already contains slices 242–245, and the 4
cluster-E tests are the only `test_play_download_background` /
`test_play_pick_buttons` members of the 11.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| E1 | **delivered-caption pin ×2** | `test_play_download_background.py` `test_completed_job_sends_file_and_edits_ack`, `test_handler_returns_immediately_while_download_blocks` | `assert [('telegram', …)] == [('telegram', …)]` with the diff at the caption: expected plain `Devon music engine`, got the fancy-font decorated header | `_SONG_LINE` pins the pre-card plain caption; production delivers the designed card (fancy header, script song/artist, Save hint line) | **YES — fixed (test pin)** |
| E2 | **sync-fallback pin ×1** | same file, `test_submit_failure_falls_back_to_synchronous_send` | `assert '✦•┈๑⋅⋯ ⋯⋅๑┈•...peacethefirst' == '✦•┈๑⋅⋯ ⋯⋅๑┈•...peacethefirst'` — header line differs (`Devon music engine` vs `𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼`), then the song line | Same stale `_SONG_LINE`, asserted against the fallback's returned text | **YES — fixed (same pin)** |
| E3 | **dressed-final pin ×1** | `test_play_pick_buttons.py` `test_body_edits_plain_final_without_buttons` | `assert '✦•┈๑⋅⋯ ⋯⋅๑┈•... was blocked.' == "couldn't dow... was blocked."` — the edit carries the decorated header + script title prepended | `_play_download_bg` dresses the final in `render_music_stage` before editing the ack; the test pins the bare final | **YES — fixed (test pin)** |

### Why the fix is test-side, not production-side

- **E1/E2 are pins, not production.** The designed card is the
  current contract (owner correction 2026-11-30, same card slice
  245 re-pinned for FEAR/NF); the tests pin the pre-card caption.
  Re-pinning `_SONG_LINE` to the literal card keeps the tests
  pinning the exact delivered copy — the equality assertions
  prove it byte-for-byte.
- **E3 is a pin, not production.** Dressing the final in the
  stage card before the ack edit is the current contract (the
  ack is a designed surface like every other stage message); the
  test pins the bare text. Re-pinning to the literal dressed
  text keeps the test pinning the exact edit — and the
  `buttons == []` law (plain final ⇒ no keyboard) is asserted
  unchanged.
- **Deliberately NOT done:** no change to `render_music_caption`
  or `render_music_stage` or the card design, no change to
  `_play_download_bg`'s dressing, no picklist-floor change, no
  change to the dead-link guard, no test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_e.py p1` — background success (bg-1 shape, isolated) | `out ''`, sent `['⏳ Song']`, files carry the live card; edits are the live-computed `_STAGE_VERIFYING` / `_STAGE_UPLOADING` (already passing pins), deletes `['m1']`; `job.result` delivered/sent True, `ack_deleted` True |
| `probe_e.py p2` — sync fallback (bg-11 shape, isolated) | Returned text is the same live card as P1, byte-for-byte; file caption identical |
| `probe_e.py p3` — pick-buttons plain final (btn-9 shape, isolated) | Edit text is the dressed stage: header + `♪ 𝒽𝒶𝓏𝒶 𝒷𝓎 𝒸ℴ𝓇𝒾𝓏ℴ ♫` + `(^～^;ゞ ♪` + divider + the plain final; `== render_music_stage("haza by corizo", "", final)` exactly; `buttons == []` |
| glyph check | Live header codepoints identical to slice 245's `_FEAR_LINE` header; song `𝒮ℴ𝓃ℊ` = U+1D4AE/U+2134/U+1D4C3/U+210A, artist `𝒜` = U+1D49C; dressed title `𝒽𝒶𝓏𝒶 𝒷𝓎 𝒸ℴ𝓇𝒾𝓏ℴ` script codepoints dumped and matched |
| live caption vs `render_music_caption("Song", "A")` | Card body identical; the live caption adds the Versions/Lyrics/Save hint lines the delivery appends after the card (the diff is exactly those 4 lines) |
| alone reproductions (plain) | all 4 fail alone plain with the batch symptom |
| alone reproductions (isolated) | all 4 fail alone isolated with the batch symptom — ledger-independent |

## Fix

Two files (`tests/test_play_download_background.py`,
`tests/test_play_pick_buttons.py`, 32 insertions / 4 deletions).
No production file touched. No limit, cap, or behaviour changed.
No test deleted.

- **`_SONG_LINE` re-pinned to the designed card (test pin).**
  The literal `render_music_caption("Song", "A")` output plus
  the delivery's Versions/Lyrics/Save hint lines (fancy-font
  header, script song/artist, the Save hint line), with a
  comment citing slice 245's `_FEAR_LINE` shape and the
  probe. Fixes E1 (both caption assertions) and E2 (the
  fallback return assertion). Verified byte-for-byte: the
  module literal `==` the probe-extracted live caption.
- **`_DRESSED_FINAL` added + assertion re-pinned (test pin).**
  The literal dressed stage for the plain final
  (`render_music_stage("haza by corizo", "", final)`), with a
  comment naming the dressing and that the test's law is
  unchanged. The assertion becomes `_text == _DRESSED_FINAL`;
  `buttons == []` is asserted exactly as before. Verified
  byte-for-byte: the module literal `==` the probe-extracted
  live edit.

Not done: no production change, no card-design change, no
`_play_download_bg` change, no picklist-floor change, no change
to the failure-ledger or the dead-link guard.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 4 fixed tests pass alone in all 3 after-runs in both modes
(24/24; `runs/alone_tgt_after_plain_r1..3_*` /
`runs/alone_tgt_after_iso_r1..3_*`). Before, each failed alone
plain and isolated with the batch symptom.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 4 | 0 / 4 | **4 / 4, 4 / 4, 4 / 4** | **4 / 4, 4 / 4, 4 / 4** |
| full files (22 tests) | 18 / 22 (4 fail) | 18 / 22 (4 fail, negctrl file run was plain; isolated alone runs prove the same 4) | **22 / 22 (exit 0)** plain ×3 | **22 / 22 (exit 0)** isolated ×3 |

Negative control: the fixed files were copied to scratch
(`negctrl_fixed_test_play_download_background.py`,
`negctrl_fixed_test_play_pick_buttons.py`), the base blobs
restored over the worktree copies via
`git show 3c929b3e:tests/test_play_download_background.py` and
`git show 3c929b3e:tests/test_play_pick_buttons.py` (no stash),
and the files re-run — **all 4 fail again with the identical
failset** (`runs/bg_btn_before.*`, 22:18/4) **and identical
failure texts** (modulo tmp paths). The full picklist batch was
also re-run on the base blobs — **450:439/11/0, all 4 E tests
fail again** (`runs/picklist_negctrl.*`). The fixed files were
then restored from the scratch copies; `diff` of the restored
files vs their saved copies empty and `git diff --stat` back to
exactly the fix (2 files, 32 insertions / 4 deletions). The
header pins are what flip the tests.

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_play_download_background.py` (13 tests) + `tests/test_play_pick_buttons.py` (9 tests) — 22 total, none added/removed | 18 / 22 plain (4 fail) | **22 / 22 (exit 0)** plain ×3 and isolated ×3 |

### Picklist-exercising files in full (20 files)

| | before (negctrl batch) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 439 / 11 / 0 | **443 / 7 / 0** | **443 / 7 / 0** | **443 / 7 / 0** |
| failure-set diff vs before | — | exactly the 4 fixed | same | same |

The three after failsets are identical to each other (apart from
the failset header path). The 7 remaining failures are F ×4, G
×2, plus the known time-of-day flake (see below). The CardStore.save
flake (cluster H) fired in **none** of the after batches this
slice (and not in the negctrl batch either).

**The digest time-of-day flake (not one of the 51).**
`tests.test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
fails in the negctrl batch and in all 3 after batches, and fails
alone at 03:01 UTC (`runs/alone_digest_alone.*`). It is the
pre-existing flake slices 244/245 documented: the test pins `now`
to noon today while the tick requires ≥5 posts in the last 6h
before `now` (`groups.py:1786-1788`, `window_s = 6 * 3600`); the
posts are timestamped at the real clock. These batches ran in the
small hours UTC, so it fails at this hour and passes after 06:00
UTC. It is in the before failset too, so the before→after diff is
unaffected. No file in this slice touches it.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs). Note: the before run here used the fixed tree, which
is equivalent to base for this set — neither touched file is in
the commerce list and no production code changed.

**The first commerce-before attempt was killed by a runtime
restart** at ~96% through, with no summary and no junitxml — a
partial run, never reported as complete (kept as
`runs/commerce_before_attempt1_partial.txt`); re-run from
scratch once per the guard, ~5m00s, completed cleanly.

### Social organ tests (49 files, slice-165 definition)

| | slice 245 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 245's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 245's isolated after set |

Plain run: ~17m11s (1030.820 s), isolated run: ~19m35s
(1175.005 s), single attempt each, both completed cleanly. No
test flips in either direction — expected: no touched file is
in the social 49 and no production code changed. The 2 failures
are the same G ×2 `cryptography`-missing pair:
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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: `site_error`) | same (`http_403` on the isolated run) |

Plain + isolated ~6m17s combined, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched files

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_play_download_background.py` | All checks passed | **All checks passed** |
| `tests/test_play_pick_buttons.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix re-pins two header
literals and adds comments — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (run together with `test_stale_numbers.py`: 9/9,
exit 0 after the census re-pin).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s246/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s246/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s246/tmp`.

- Exit code: **0**, single attempt, ~3m49s (229.444 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–245. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s246/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s246/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. No probe pollution: every
probe ran with isolated `NM_HOME`.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 603,
slice 245 left it at 599) grew by the suite's own recordings
from the required plain runs (synthetic `*.test` URLs from the
picklist batch, the YouTube fixture URL, archive.org, Boomplay
`http_403` entries), left in place.

## Census

Regen was required: the fix adds 10 non-blank, non-comment
lines, so total lines moved 2,264,205 → **2,264,215**
(`nomorals/` 1,472,370 unchanged). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`tests/test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,215**, test functions **53,335**
(unchanged), test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,370, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The remaining 6 picklist-file failures** (clusters F–G from
  slice 242's triage, plus the digest flake): F ×4
  (surface-laws — ButtonHonesty ×2 + PresentationFlow ×2),
  G ×2 (living-chat-p2 — TestCardHost supersede-never-edits +
  TestRenderForms update-form pin). Cluster F is the
  next-largest fixable cluster. The picklist floor's ambiguous
  shapes (bare-title reposts, covers by a different artist)
  remain a behaviour decision for the owner — untouched by this
  slice.
- **The demonstrator header pin**
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only): cluster E styled-header drift, same
  family as this slice's pins, but NOT one of the batch's 4 E
  failures — the demonstrator file is not among the 20 picklist
  files. Left deliberately; fixing it belongs with cluster E
  (or its own slice), not silently folded into this one.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — fired in none of this slice's batches (3 after + 1 negctrl),
  so no new evidence either way. A synchronous-flush or
  retrying assertion in that test would be the fix; not this
  slice's scope.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the small hours UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_play_download_background.py` — `_SONG_LINE`
  re-pinned to the designed card (fancy-font header, script
  song/artist, Save hint line) + comment (15 changed lines).
- `tests/test_play_pick_buttons.py` — `_DRESSED_FINAL` literal
  added + plain-final assertion re-pinned to it, `buttons == []`
  unchanged (21 changed lines).
- `README.md` — census re-pin (total lines 2,264,205 →
  2,264,215; measured branch slice245 → slice246), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE246.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s246/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_bgbtn.sh` / `run_alone.sh` (repeat runners),
  `runs/` (picklist negctrl + after ×3 + bgbtn before + bgbtn
  after plain/iso ×3 + targets alone before plain/iso + targets
  alone after plain/iso ×3 + digest alone + commerce before
  (first attempt killed by a runtime restart, partial kept) +
  commerce after + stale/clock after + social plain + isolated +
  neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log`, `iso_home_*` / `iso_nmhome_*`
  (isolated homes), `nm_home_doctor/` + `doctor_home/`
  (isolated doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_added.txt` / `realhome_removed.txt` +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_play_download_background.py` /
  `negctrl_fixed_test_play_pick_buttons.py`
  (negative-control restore sources),
  `probe_e.py` / `probe_p1.txt` / `probe_p2.txt` / `probe_p3.txt`
  (pristine-base probes), `e_targets.txt` (the 4 target node
  ids), `tmp/` (pytest TMPDIR).
