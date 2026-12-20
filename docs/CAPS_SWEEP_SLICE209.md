# Caps sweep — slice 209: re-pin the two adaptive Home-row pins

## What this slice did

Fixed cluster E from slice 206's triage (the 2 adaptive `_with_home`
Home-row failures — stale pins, not a production bug): the two pins
in `tests/test_gapfix_dynamic_buttons.py` predated the Home row that
`adaptive_buttons_for` kind handlers append to every pushed screen.
Both pins are re-pinned at the same strength to the current deliberate
contract, with the trailing row pinned as the Home row so a stray
extra row could not satisfy them — the same discipline as slice 206's
engage footer-identity pin. No production code touched, no test
deleted, no assertion loosened. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s209`, base `d2ac9704`
(slice 208 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s209/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

`adaptive_buttons_for` kind handlers append the Home row via
`_with_home` (`nomorals/social/chat/adaptive_buttons.py:119`,
docstring: "every pushed screen gets a way back to its parent, so
no tap ever strands the user on a random page"). Production is the
right side: the Home row is the deliberate contract, and it is not
confined to these two kinds — `_with_home` is called from 12 kind
handlers (`_nav_rows`, `_scheduled_buttons`, `_pulse_buttons`,
`_motivation_buttons`, and the rest), so every kind strip carries
the same row. The two pins assert the pre-Home shape:

- E1 `TestPulseButtons::test_each_listed_proposal_gets_its_decision_row`
  (`:112`): `assert len(kb) == 2` — the keyboard is 2 proposal
  decision rows + the Home row (`[('🏠 Home', 'menu')]`), so
  `assert 3 == 2`.
- E2 `TestGridPacking::test_failed_scheduled_strip_packs_two_per_row`
  (`:530`): `assert [len(row) for row in kb] == [2, 1]` — the
  failed-scheduled strip is Jobs/Status (2), Re-run (1), plus the
  1-wide Home row, so `assert [2, 1, 1] == [2, 1]`.

Diagnosis (slice-186 way) for both: **(a) the test pins a wrong /
incomplete expectation** — production is the right side. The Home
row is navigation, not a decision/action row, and removing it would
contradict the buttons-everywhere contract (owner rule 2026-12-07;
slice 48 and slice 206 already re-pinned stale button expectations
to a current deliberate design the same way).

## Fix

Test-only, one file, 12 insertions / 2 deletions.

`tests/test_gapfix_dynamic_buttons.py`:

- E1 (`:109-118`): the row-count pin goes 2 → 3, with an added
  assertion pinning the trailing row as the Home row
  (`kb[-1] == [adaptive_buttons.HOME_BUTTON]`), so three stray
  rows could never satisfy it. The decision-button payload
  assertions below it are unchanged.
- E2 (`:532-541`): the row-shape pin goes `[2, 1]` → `[2, 1, 1]`,
  with the same trailing-row-as-Home pin.

No assertion loosened: every pin still asserts the exact row
count / exact row shape; the expected value grew to the current
contract, and the Home-row identity pin is strictly stronger than
the old count alone.

Negative control (`neg_control.py`): with the Home row suppressed
in production (`_with_home` patched to the identity), both
re-pinned tests fail — on exactly the missing Home row (pulse
rows 2, not 3; scheduled rows `[2, 1]`, not `[2, 1, 1]`). The
pins test the Home row, not the strips alone.

## Before / after

### Cluster tests alone (2 tests)

| | before | after | negative control (Home suppressed) |
|---|---|---|---|
| passed / failed | 0 / 2 | **2 / 2** | **0 / 2** |

The before failures are the base run's own assertions (the old
pins failing on current production), each with the exact Home-row
symptom quoted above.

### Touched file in full — `tests/test_gapfix_dynamic_buttons.py` (31 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 29 / 2 / 0 | **31 / 0 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 208 after | after plain | after isolated (retry, see note) |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1020 / 16 / 1 (+1 error) | **1022 / 14 / 1 (+1 error)** | **1022 / 14 / 1 (+1 error)** |
| failure set | 16 + 1 error | **s208-after minus exactly the 2 cluster tests** | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

The diff of the failure set against slice 208's
`social_after_failset` is exactly the 2 cluster-E lines — no
other test moved in either direction, plain or isolated. The
presentation ticket-render timing flake slice 206 recorded did
NOT fire in either run.

Plain run: ~17 min, single attempt, completed cleanly.
Isolated-attempt note: the first isolated attempt was killed by
a runtime restart ~17m in (at ~83% of the set, no junitxml
written — pytest writes it at the end, so nothing partial is
reported as complete; the partial stdout is kept as
`runs/social_after_iso_attempt1_partial.txt`). Per the guard it
was retried once from scratch; the retry completed cleanly in
~16m and is the isolated run reported above. Both attempts are
reported here honestly; no partial run is reported as complete.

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
| skip | `test_9_boomplay_search_live` (http_403) | same test (http_403) |

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_dynamic_buttons.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the re-pins assert row counts
and row shapes only — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-run as a gate; the full social runs
above are the regression cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s209/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s209/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s209/tmp`.

- Exit code: **0**, single attempt, ~228 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 57.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–208. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s209/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s209/realhome_leaked/`. Final diff
vs the before snapshot: nothing except the transient
`claims.db-shm` / `claims.db-wal` sidecars, which flicker with
SQLite checkpointing (see slice 207's real-home note) — the real
home is exactly as it was.

## Census

No regen: this slice adds/removes no `.py` file and no test —
2 tests re-pinned in place — so no count moved.
`tests/test_stale_numbers.py` was not re-run (nothing to go
stale).

## Leftovers

The remaining social-organ failures, by slice 208's leftover
table minus cluster E (fixed here): **14 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| D (`schedule_post` durable-scheduler shim) | 2 | `test_social_content_pipeline_failures.py::test_518_schedule_post_failure_keeps_queue_schedule`, `test_ws3p6_content_cell.py::test_schedule_post_refuses_a_scheduler_without_schedule_once` |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 8 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`), S6–S8 WhatsApp caption placement (`test_whatsapp_button_forms.py::MediaFormTests::test_menu_on_its_banner_rides_a_followup_list`, `test_video_note_keyboard_rides_a_native_followup`, `test_voice_note_keyboard_rides_a_native_followup`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Cluster C is now the largest remaining cluster at 1 (the other
fake, C2) — the next natural slice is the remaining clusters
C/D, largest first; the presentation ticket-render timing flake
slice 206 recorded is still its own small follow-up (it did not
fire in this slice's runs).

## Files changed

- `tests/test_gapfix_dynamic_buttons.py` — the 2 adaptive
  Home-row pins re-pinned to the current contract (row counts
  2 → 3 and `[2, 1]` → `[2, 1, 1]`, each with a trailing-row-as-
  Home identity pin; 12 insertions / 2 deletions).
- `docs/CAPS_SWEEP_SLICE209.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s209/` —
  `neg_control.py` (Home-suppressed negative control),
  `failset.py` (junitxml extractor), `social_files.txt` (organ
  file list), `runs/` (`cluster_before/after`, `cluster_negctrl`,
  `touched_file_before/after`, `social_after/after_iso` +
  `*_failset.txt`, `social_after_iso_attempt1_partial.txt`,
  `neighbours9_after/after_iso` `.txt/.xml`), `ruff/` (base
  blob + base/after outputs), `doctor.log` (exit 0,
  14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 7 moved files), `tmp/` (pytest TMPDIR).
