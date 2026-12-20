# Caps sweep — slice 219: re-pin the drafts-list header to the current board contract (S4)

## What this slice did

Closes single S4, the last remaining triage single from slice 206 —
`DraftsTests::test_list_frames_the_batch_verbatim`
(`tests/test_presentation_phase3b.py:191`). The test compared the
/drafts board against the morning-digest render
(`render_review_batch`, header `📝 <b>1 DRAFT NEED REVIEW</b>`);
the board has rendered the paged full-detail page
(`render_review_page`, header
`📝 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>`) since the
2026-12-07 board reshape. The fix is test-only, at the pin: the
raw render is now the helper the board actually cards, and the
header is pinned explicitly at the same strength. The verbatim
proof stands intact — header, full-detail draft row, and
page/count footer must all ride inside the card. No production
code is touched; no assertion is loosened. No other queue item
touched.

Worktree `~/workspace/nomorals-2.0-gc-s219`, base `93b8dd11`
(slice 218 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s219/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

The board (`_control_drafts("")`,
`nomorals/agents/partner/runtime_system.py:4857+`) builds its page
through `_render_drafts_board_page`, which cards
`render_review_page(items, page=1, pages=1, total=1)`
(`nomorals/social/drafts.py:641-674`, docstring: "One /drafts board
page: the page's items at FULL detail, globally numbered"). The
test's raw was `render_review_batch` (`drafts.py:617-640`,
docstring: "The morning digest: '3 drafts need review' with one
line each") — a different render, the digest's own, which the
morning briefing (`nomorals/agents/morning_briefing.py:1553`) and
the social tool (`nomorals/tools/social.py:1160`) still use. The
two renders differ in header and footer (the draft row is the
same for a short draft):

Probe (`probe_s4.py`, same rig as the test):

```
render_review_batch (test's old raw):
  📝 <b>1 DRAFT NEED REVIEW</b>
  1. [56/100 · none] hello world draft content here
  tap a draft to review it, or say "post them all".

render_review_page (the board's plain text):
  📝 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>
  1. [56/100 · none] hello world draft content here
  page 1 of 1 · open one: /drafts show <n>

board (carded):
  🏆 **Drafts**
  📝 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>
  1. [56/100 · none] hello world draft content here
  page 1 of 1 · open one: /drafts show <n>
  _𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁_
```

The new header is the deliberate current contract, not a
regression to chase in production: `render_review_page`'s
docstring names it the board page, `section()` uppercases the
title (`nomorals/social/chat/style.py:48-50`), and the sibling
board test pins the same header shape at 2 drafts —
`tests/test_ws3p2_draft_review.py:265` asserts
`"DRAFTS — PAGE 1 OF 1 (2 TO REVIEW)"` — with a comment naming
the old batch shape superseded by the 2026-12-07 reshape. This
is a stale pin, not a production bug: production is the right
side, the same verdict slice 206 gave the cluster-A pins.

Reproduced alone on base: the test fails with the exact header
mismatch quoted in slice 206 —

```
AssertionError: '📝 <b>1 DRAFT NEED REVIEW</b>' not found in
'🏆 **Drafts**\n\n📝 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>\n\n
1. [56/100 · none] hello world draft content here\n\n
page 1 of 1 · open one: /drafts show <n>\n\n
_𝗣𝗼𝘄𝗲𝗿𝗲𝗱 𝗯𝘆 𝗽𝗲𝗮𝗰𝗲𝘁𝗵𝗲𝗳𝗶𝗿𝘀𝘁_'
```

## Fix

Test-only, one test, `tests/test_presentation_phase3b.py`
(`test_list_frames_the_batch_verbatim`, 14 insertions /
2 deletions):

- Import: `render_review_batch` → `render_review_page`
  (`nomorals.social.drafts`).
- Raw: `render_review_page([(n, draft) for n, draft in
  enumerate(pending, 1)], page=1, pages=1, total=len(pending))`
  — the same items, page, and count the board renders, so
  `_assert_lines_verbatim` still proves every non-empty line of
  the board's plain text rides verbatim inside the card:
  header, full-detail draft row, page/count footer.
- Added an explicit header pin —
  `📝 <b>DRAFTS — PAGE 1 OF 1 (1 TO REVIEW)</b>` — alongside
  the existing `"open one: /drafts show <n>"` pin, so the header
  contract is pinned directly as well as through the verbatim
  comparison.
- A comment on the pin records why the digest render is the
  wrong raw (digest vs board page, with the reshape context), so
  the next reader does not "fix" it back.

No assertion loosened: the verbatim comparison still covers
every line; the header pin is strictly additional. No production
code touched; no test deleted.

Emoji note (caught by the test itself, not by eye): the first
draft of the explicit pin used U+1F4CB (📋, clipboard) and failed
— production's section emoji is U+1F4DD (📝, memo), the same
codepoint in both `render_review_batch` and
`render_review_page`. The pin now carries U+1F4DD, verified by
codepoint check against `nomorals/social/drafts.py`
(`0x1f4dd` in all three `section("📝", …)` calls and in the pin).
The two glyphs are near-identical on screen; copy the codepoint,
do not retype the emoji.

## Before / after

### Target test

| | alone (before) | alone (after, 3×) | negative control |
|---|---|---|---|
| result | **fail** — header mismatch (`:193`) | **pass** 3/3 | **fail** — base pin re-fails |

Negative control: the base blob of the file (`git show
93b8dd11:tests/test_presentation_phase3b.py`, copied to a scratch
copy, never `git stash`) was put in place of the fixed file and
the test re-run — it fails on the same `:193` header mismatch
(`s4_negctrl.xml`). The fixed file was then restored and the
diff re-verified as exactly the fix (14 insertions / 2
deletions). The pins test the current contract, not the test
alone: with the old raw the test fails, with the new raw it
passes, and the probe above shows the pinned values are what
production actually renders.

### Touched file in full — `tests/test_presentation_phase3b.py` (38 tests)

| | before (base) | after |
|---|---|---|
| passed / failed / skipped | 37 / 1 / 1 | **37 / 0 / 1** |

The 1 before-failure is S4. The 1 skip is the same in both runs:
`RunsTests::test_stop_receipt_stays_a_plain_outcome_line`
skips when no stoppable run ticket is on the board (conditional
skip, not a failure). The slice-212 flake test in this file,
`RunsTests::test_show_frames_the_ticket_or_says_so_plainly`,
passes in both the before and after runs — it does not flip.

### Social organ tests (49 files, slice-165 definition)

| | slice 218 after (plain #1) | after plain #1 | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1028 / 9 / 1 (+1 error) | **1028 / 8 / 1 (+1 error)** | **1028 / 8 / 1 (+1 error)** |
| failure set | 9 + 1 error | **s218-after minus exactly S4** | **identical to plain after** |

Plain #1: 1073 s (~17m53s), single attempt. Isolated: 1172 s
(~19m32s), single attempt. No run was killed by a restart.

The failure-set diff against slice 218's plain-#1 after-set is
exactly one line out (S4) — nothing else moves in either
direction. The 6 trendops-flake tests are present in both
sets (see below). Plain and isolated failure sets are
identical modulo the failset extractor's path header line
(`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`).

Remaining failures in the set (8 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- Trendops flake ×6 (below).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

### Observed, not one of the slice's failures: the trendops render-QA flake (6 tests)

Present in both after-runs, identical to slice 218's sets:

- `tests/test_trendops_museum.py::TestRenderManifest::test_manifest_carries_real_qa_verdict`
- `tests/test_trendops_museum.py::TestRenderManifest::test_stamp_sets_draft_id`
- `tests/test_trendops_museum.py::TestTrendopsExhibitor::test_render_becomes_artifact`
- `tests/test_trendops_museum.py::_RuntimeRig::test_apply_stamps_draft_onto_museum_card`
- `tests/test_trendops_watchvideo.py::TestWatchRealRender::test_real_cut_passes`
- `tests/test_trendops_watchvideo.py::_ChatRig::test_reply_carries_qa_pass`

Same mechanism slice 217 measured: the 2.0 s cut's ratio sits
at 1.42 against the 1.8 QA threshold. Not caused by this slice
(it fires in plain and isolated alike, and this slice touches
only one test's pins in a file the flake never imports); recorded
here, not fixed — its own follow-up, as slices 217–218 left it.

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
| skip | `test_9_boomplay_search_live` (http_403) | same |

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_presentation_phase3b.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the re-pin asserts render
lines only — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-pinned. Its state is exactly its base
state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s219/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s219/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s219/tmp`.

- Exit code: **0**, single attempt, ~232 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 55.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–218. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s219/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 6 test files into the real home — the failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav` (same shape
as slice 218, fewer files — one full plain run this slice).
Per the slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s219/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars appeared in
the file diff this time.)

## Census

Regen was required: the fix adds net +5 non-blank,
non-comment lines to the test file, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs`
(`'2,263,728 non-blank' not found`, README still pinned
2,263,723). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,723 → **2,263,728** (+5), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice219`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

S4 is now closed — the last triage single from slice 206. The
remaining social-organ failures, by slice 218's leftover table
minus S4: **2 failures + 1 error**, plus the trendops flake.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |
| Trendops render-QA flake | 6 | `test_trendops_museum.py` ×4 + `test_trendops_watchvideo.py` ×2 (2.0 s cut ratio 1.42 vs 1.8 threshold) |

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 218's newly observed `tests/test_ws3p1_measurement_spine.py::TestEnsureJobs`
  ×2 (`test_metrics_job_registers_routine_and_idempotent`,
  `test_weekly_content_ensure_untouched`) — same stale exact-dict
  shape on the sibling registrars; a later slice owns them.
- Slice 211's adjacent defects:
  `tests/test_gapfix_music_engine_v2.py::TestOneMessageDelivery`
  ×2 (stale fancy-glyph pin) and the Baileys burst-guard shared
  durable state (`data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes).
- Slice 212's ratchet-drift note, unchanged:
  `tests/test_no_direct_clock.py` fails at base on
  `tests/test_games_economy_branch.py` (11 direct clock reads vs
  baseline 9) — a later slice owns that drift.
- Slice 213's gapfix192 `/game` failover note:
  `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base (answers with a `read go …` document
  instead of the game list).

## Files changed

- `tests/test_presentation_phase3b.py` — the S4 test's raw
  render switched from the morning digest
  (`render_review_batch`) to the board's paged render
  (`render_review_page`), plus an explicit current-header pin
  (14 insertions / 2 deletions).
- `README.md` — census re-pin, 3 spots (2,263,728 lines;
  branch slice219).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice219).
- `docs/CAPS_SWEEP_SLICE219.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s219/` —
  `probe_s4.py` (digest vs paged vs board renders),
  `test_presentation_phase3b_base.py` /
  `test_presentation_phase3b_fixed.py` (negative-control copies),
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (social plain +
  isolated + neighbours + file before/after + s4 before/after/
  negctrl + stale + ratchet `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
