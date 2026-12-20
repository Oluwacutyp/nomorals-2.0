# Caps sweep — slice 207: fix the `/draft:<action>:<id>` stamp UNKNOWN COMMAND overwrite in `handle_control`

## What this slice did

Fixed cluster B from slice 206's triage (the 10 `/draft:<action>:<id>`
stamp failures — a production defect, not a stale pin): every review
card's button tap that re-entered through `handle_control` was answered
with the UNKNOWN COMMAND card, so the review cards' buttons were dead
taps. One production change (the wrapper's unknown-slash branch no
longer overwrites a reply the inner dispatch already produced), one
guard test proving a genuinely unknown command still gets the UNKNOWN
COMMAND card, and one line on the shared test fake that the stamp fix
unmasked (see "The masked second defect" below). No other queue item
touched.

Worktree `~/workspace/nomorals-2.0-gc-s207`, base `9fdb26de`
(slice 206 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s207/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

`PartnerRuntime.handle_control` (`nomorals/agents/partner/runtime.py:12626`)
parses the text first; `parse_control` returns `None` for a colon
stamp (the whole stamp is one "word", not a catalog kind), and the
wrapper's `command is None` branch returned `_help_unknown_reply`
unconditionally whenever the text started with `/` and a message was
present — discarding the answer `_handle_control_inner` had already
produced by routing the stamp to `_draft_callback` (the interception
at `:13070`, same shape as cardtap). So every `/draft:…` through
`handle_control` was overwritten with UNKNOWN COMMAND. The inner
dispatch, for its part, returns `""` for a genuinely unknown slash
(`:13173`, "not actually a control command; let normal flow handle
it") — so "inner produced nothing" is exactly the genuinely-unknown
shape, and the fix keys off it.

## Fix

Production, one branch in `handle_control` (`runtime.py`, the
`command is None` branch, now :12708-12733): the unknown card is
only returned when the inner dispatch produced no answer at all —
reply empty (string or `.text`) AND no deliveries during the
dispatch (`_control_deliveries.get() > delivered_before`, the same
send-during-dispatch signal the parsed-command empty branch below
already uses). A stamp the inner dispatch answered (a non-empty
reply, or an answer delivered by sending) stands; only a dispatch
that produced nothing falls through to the card. That preserves the
unknown-command behaviour for genuinely unknown commands (the inner
dispatch returns `""` for one) and also stops the wrapper overwriting
a plugin-claimed kind's reply, which had the same shape.

Test, `tests/test_ws3p2_draft_review.py`:

- `CallbackRouteTests::test_genuinely_unknown_command_still_gets_unknown_card`
  (new guard): `/stauts` through the same rig still answers with the
  UNKNOWN COMMAND did-you-mean card naming `/status`.
- `_FakeSocialManager.publish` gains `identity=None` (see below).

No assertion loosened, no test deleted, no production behaviour
changed for any parsed command — the `command is not None` paths
are untouched.

## The masked second defect (found by this slice, fixed as part of it)

With the stamp routing again, the two POST taps (B7, B10) still
failed — not on UNKNOWN COMMAND any more, but on
`"draft action failed: _FakeSocialManager.publish() got an unexpected
keyword argument 'identity'"`. Production's `execute_post`
(`nomorals/social/drafts.py:978`) passes `identity=identity` to
`manager.publish` (production's `SocialManager.publish` accepts it,
`nomorals/social/manager.py:216`); this file's fake predates the
parameter. At base the wrapper overwrite had hidden it: the post tap
never reached `_draft_callback`, so the stale fake never ran. This is
slice 206's cluster C1 — the same fake, the same file, the documented
fix shape ("add `identity=None` to the fakes"). Fixing it is required
for B7/B10 to pass at all, so it is done here as part of cluster B's
pass path, in a file this slice already touches. Consequence, measured
and reported (not silent): C1
(`BoardTests::test_text_path_posts_and_discards_by_number`) flips to
passing too — the 11th flip in the failure-set diff below. C2 (the
other fake, `tests/test_ws3p6_content_cell.py`) is NOT touched; it
stays a leftover.

## Before / after

### Cluster tests alone (10 tests + the new guard)

| | before | after | negative control (production reverted to base) |
|---|---|---|---|
| passed / failed | 0 / 10 | **10 / 10** (11 / 11 with the guard) | **0 / 10** (guard passes on base too, as it must) |

The before failures are the base run's own assertions (UNKNOWN
COMMAND cards, `assert 2 == 1` on the board taps). The after run
is the 10 cluster tests + the guard test in one invocation.

Negative control: the fixed `runtime.py` was copied to scratch,
the base blob restored over the worktree copy via
`git show 9fdb26de:nomorals/agents/partner/runtime.py` (no stash),
the 11 tests re-run (exactly the 10 cluster tests fail again, the
guard passes), then the fixed file restored from the scratch copy
(`diff -q` clean, `git diff --stat` back to the two intended
files). The wrapper fix is what flips the 10.

### Touched files in full — `test_draft_button_taps.py` + `test_drafts_list_next.py` + `test_ws3p2_draft_review.py` (41 tests)

| | after |
|---|---|
| passed / failed / skipped | **41 / 0 / 0** |

At slice 206's after-state the same three files were 41 tests with
11 failing (10 cluster B + C1); all 11 now pass, plus the new guard
test makes 41 collected → 41 passed. (Slice 206's touched-files
table covered a different pair of files; the count here is the
three files this slice's cluster lives in.)

### Social organ tests (49 files, slice-165 definition)

| | slice 206 after | after plain | after isolated |
|---|---|---|---|
| collected | 1037 | 1038 (+1 guard test) | 1038 |
| passed / failed / skipped | 1005 / 30 / 1 (+1 error) | **1017 / 19 / 1 (+1 error)** | **1017 / 19 / 1 (+1 error)** |
| failure set | 30 + 1 error | **s206-after minus exactly 11** | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

The 11: the 10 cluster-B tests + C1 (the masked-defect flip,
explained above). No other test moved in either direction — the
diff of the failure set against slice 206's `social_after_failset`
is exactly those 11 lines. The +12 passed vs slice 206 is
10 (cluster B) + 1 (C1) + 1 (guard test). The presentation
ticket-render timing flake slice 206 recorded did NOT fire in
either run.

Plain run: ~20 min, single attempt, completed cleanly.
Isolated run: ~22 min, single attempt, completed cleanly.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

## Ruff on the touched files

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply):

| file | base | after |
|---|---|---|
| `nomorals/agents/partner/runtime.py` | 55 errors (pre-existing) | **55 errors, identical rule sets** — the diff is only line-number shifts from the +18 added lines |
| `tests/test_ws3p2_draft_review.py` | clean | **clean** |

No new ruff finding in either file.

## Clock ratchet

No clock reads added or removed — the fix reads a delivery
counter, not a clock — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-run as a gate; the full social runs
above are the regression cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s207/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s207/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s207/tmp`.

- First attempt: killed by a runtime restart ~5m46s in (partial
  1,222-byte log, init lines only, no exit code, no doctor
  process left running). Per the guard it was retried once from
  scratch with freshly wiped homes; the retry is the run
  reported below. Both attempts are reported here honestly; no
  partial run is reported as complete.
- Retry exit code: **0**, single attempt, ~351 s, captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 59.1GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–206. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s207/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 7 test files into the real home — the usual failure
telemetry `~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 7 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s207/realhome_leaked/`.

Two further diffs vs the before snapshot, neither a leak to move:

- `~/.nomorals/failures/agents.partner.json` was absent in the
  mid-run snapshot and present again in the final one: the file
  is generated failure telemetry, and `FailureStore.clear()`
  (`nomorals/core/failure_store.py:331-339`) deletes its ledger
  file by design — a test's clear during the runs, regenerated
  on the next failure write. No user data; nothing to restore.
- `~/.nomorals/shared/claims.db-shm` / `claims.db-wal` are
  present in the final snapshot: transient SQLite sidecars that
  flicker with checkpointing (same as slice 206). They are live
  database state, not leaks — not moved, not deleted.

Final diff vs the before snapshot: only those two transient
sidecars.

## Census

Regen was required: this slice adds one test (the guard), so
`test_defs` moves. Ran
`~/workspace/cap-sweep-scratch/s142/regen_census.py` and updated
README 3 spots + `docs/SUITE_RUNTIME.md` in the same commit:

- test functions 53,321 → **53,322** (+1 guard test); test files
  2,561 (unchanged); total lines 2,263,507 → **2,263,552**;
  `nomorals/` lines 1,472,287 → **1,472,293**; total files 5,868
  (unchanged). Measured date/branch updated to 2026-12-19 on
  `feat/games-classes-improve-slice207` in all four spots.
- `tests/test_stale_numbers.py`: **7 / 7 pass** after the regen.
- No `.py` file was added or removed between the regen and the
  commit.

## Leftovers

The remaining social-organ failures, by slice 206's triage table
minus cluster B (fixed here) and minus C1 (flipped here as the
masked-defect consequence): **19 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| D (`schedule_post` durable-scheduler shim) | 2 | `test_social_content_pipeline_failures.py::test_518_schedule_post_failure_keeps_queue_schedule`, `test_ws3p6_content_cell.py::test_schedule_post_refuses_a_scheduler_without_schedule_once` |
| E (adaptive `_with_home` Home row) | 2 | `test_gapfix_dynamic_buttons.py::TestPulseButtons::test_each_listed_proposal_gets_its_decision_row`, `TestGridPacking::test_failed_scheduled_strip_packs_two_per_row` |
| F (mediaorgans tool calls lack a capability grant) | 3 | `test_mediaorgans_wiring.py::TestMediaToolLoader::test_global_rhythm_tool_generates_drums`, `test_musicgen_chain_tool_runs_the_chain`, `TestWeeklyContentJob::test_tool_direct_call` |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 8 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`), S6–S8 WhatsApp caption placement (`test_whatsapp_button_forms.py::MediaFormTests::test_menu_on_its_banner_rides_a_followup_list`, `test_video_note_keyboard_rides_a_native_followup`, `test_voice_note_keyboard_rides_a_native_followup`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Cluster C is now the largest remaining cluster at 1 (the other
fake) — the next natural slice is the remaining clusters C/D/E,
largest first; the presentation ticket-render timing flake slice
206 recorded is still its own small follow-up (it did not fire
in this slice's runs).

## Files changed

- `nomorals/agents/partner/runtime.py` — `handle_control`'s
  `command is None` branch: the unknown card only when the inner
  dispatch produced no answer (19 insertions / 1 deletion,
  +18 net lines).
- `tests/test_ws3p2_draft_review.py` — the new guard test
  (`test_genuinely_unknown_command_still_gets_unknown_card`) and
  `identity=None` on `_FakeSocialManager.publish`.
- `README.md` + `docs/SUITE_RUNTIME.md` — census regen (53,322
  test functions; 2,263,552 lines).
- `docs/CAPS_SWEEP_SLICE207.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s207/` —
  `cluster_tests.txt` (the 10 node ids), `failset.py` (junitxml
  extractor), `runtime_fixed.py` (the fixed production file,
  negative-control restore source), `regen_census.txt`,
  `social_args.txt` (the 49-file organ list), `runs/`
  (`cluster_before/after/negctrl` `.txt/.xml`, `touched_files`
  `.txt/.xml`, `social_after/after_iso` `.txt/.xml` +
  `*_failset.txt`, `neighbours9_after/after_iso` `.txt/.xml`,
  `stale_numbers` `.txt/.xml`), `ruff/` (base/after outputs +
  `runtime_ruff.diff` + rule-set comparison), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_after_move.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the 7 moved files), `tmp/`
  (pytest TMPDIR).
