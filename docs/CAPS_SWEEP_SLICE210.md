# Caps sweep — slice 210: re-pin the two `schedule_post` durable-scheduler pins

## What this slice did

Fixed cluster D from slice 206's triage (the 2 `schedule_post`
durable-scheduler failures — stale pins, not a production bug):
both pins asserted the pre-shim contract, before production
grew the durable-scheduler shape (`add`/`list_jobs`/`remove`).
Both pins are re-pinned at the same strength to the current
deliberate contract, with a control half each proving the new
pin is not vacuous. No production code touched, no test
deleted, no assertion loosened (one test renamed in place —
same test count, net 0). No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s210`, base `804a21d3`
(slice 209 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s210/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

`schedule_post` (`nomorals/social/drafts.py:1179-1257`) arms
BEFORE the draft's state moves ("scheduling is either real or
it does not happen"), and offers two scheduler shapes:

- the async user scheduler's `schedule_once` +
  `social.post_draft` action (the historical path — queues
  first, then arms);
- the durable agents scheduler (`add`/`list_jobs`/`remove` —
  the LIVE runtime scheduler, which has no `schedule_once`):
  a one-shot `at …` tool job firing `__draft_post__`.
  Its docstring: "Before this shim every live draft schedule
  was refused and the weekly pipeline's fallback marked drafts
  scheduled with nothing armed to fire them. Re-scheduling
  the same draft replaces its job."

Production is the right side: the shim is the deliberate
contract, and callers rely on the durable shape — the partner
runtime's explicit-post override calls `schedule_post` with
the live scheduler (`nomorals/agents/partner/runtime.py:10511`),
`briefs.py:1032` schedules through it, and
`content_pipeline.py:751` arms through it on both shapes
("Arms for real on BOTH scheduler shapes now"). The two pins
assert the pre-shim contract:

- D1 `test_518_schedule_post_failure_keeps_queue_schedule`
  (`tests/test_social_content_pipeline_failures.py:240`):
  `assert len(calls) == n` — `assert 0 == 6`: with a
  scheduler that has neither `schedule_once` nor `add`, the
  shim now raises before `queue.schedule` ever runs
  (arm-before-state, by design).
- D2 `test_schedule_post_refuses_a_scheduler_without_schedule_once`
  (`tests/test_ws3p6_content_cell.py:439`): `scheduler.add`
  was called (the durable branch) instead of
  `RuntimeError("schedule_once")`.

Diagnosis (slice-186 way) for both: **(a) the test pins a wrong /
incomplete expectation** — production is the right side. The
durable branch is the live scheduler's shape, and removing it
would refuse every live draft schedule again.

Probe (`probe_d1.py`, on base production) pinned the exact
current behaviour before the fix:

- `weekly_content` with a neither-shape scheduler: 6 drafts,
  **0** `queue.schedule` calls, every queued draft
  `pending_review` with `scheduled_time None`, batch still
  completing, result rows still carrying their intended
  windows (`scheduled_for > 0`), message "6 drafts ready for
  review", no "unscheduled".
- Direct `schedule_post` with a neither-shape scheduler:
  `RuntimeError("scheduler supports neither schedule_once nor
  the agents-scheduler add() — draft stays in review")`,
  draft stays `pending_review`, `scheduled_time None`.
- Direct `schedule_post` with a durable `add` scheduler:
  one `add("draft post <id>", "at …", "tool",
  {"tool": "__draft_post__", "args": {"draft_id": …,
  "platforms": []}}, routine=True)`, job returned, draft
  `scheduled`, `scheduled_time == when_ts`.

## Fix

Test-only, two files, 80 insertions / 18 deletions.

`tests/test_social_content_pipeline_failures.py` — D1 (`:214-251`):

- The docstring is re-written to the arm-before-state
  contract, and the file-top 518 verdict note gains a
  RE-PINNED paragraph (the old "queued first, fallback
  re-scheduled" shape is gone).
- The pin now asserts the queue schedule is untouched by a
  schedule failure: **zero** `queue.schedule` calls, every
  draft `pending_review` in the queue with
  `scheduled_time is None`, first draft likewise — so the
  failure keeps the queue schedule intact (unmoved) instead
  of queueing first. The batch still completing with its
  intended windows on the result rows (`scheduled_for > 0`,
  "ready for review", no "unscheduled") is still asserted:
  the result rows carry the intended window, the queue is
  what holds no schedule.
- The GoodSched second half is unchanged (the `schedule_once`
  path still queues once per draft and arms once per draft) —
  the positive control proving the pipeline still schedules
  when the scheduler can arm.

`tests/test_ws3p6_content_cell.py` — D2 (`:431-477`):

- Renamed in place to
  `test_schedule_post_refuses_a_scheduler_with_neither_shape`
  (the old name stated a contract that is no longer true —
  "without schedule_once" is not refused when `add` is
  there; same test count, net 0). The refusal is re-pinned
  to the closest testable equivalent of its intent: a
  scheduler offering NEITHER shape raises
  `RuntimeError("neither schedule_once")` before any state
  moves (draft `pending_review`, `scheduled_time None`).
- Control half: a recording durable `add` scheduler arms —
  one `add` with the exact durable shape (name
  `draft post <id>`, spec `at …`, kind `tool`, payload
  `{"tool": __draft_post__, "args": {"draft_id": …,
  "platforms": []}}`, `routine=True`), job returned, draft
  `scheduled` with `scheduled_time == when_ts`. This proves
  the refusal is about the scheduler's shape, not
  `schedule_post` being broken.
- The file's (e) header comment and the clock comment are
  re-worded to the neither-shape contract (no new clock
  reads: the test still uses `MIDDAY_TS + 3600` only).

No assertion loosened: every pin still asserts exact counts /
exact shapes; the expected values moved to the current
contract, and each pin gained the control half the old pin
lacked.

Negative control (`neg_control.py`): with the shim bypassed
by a pre-shim stub (`queue.schedule` FIRST, then raise —
patched onto both `nomorals.social.drafts.schedule_post` and
the test module's bound name, since `weekly_content` imports
it function-level), both re-pinned tests fail — **0 / 2**.
The pins test the arm-before-state order, not the
pipeline/draft machinery alone.

## Before / after

### Cluster tests alone (2 tests)

| | before | after | negative control (shim bypassed) |
|---|---|---|---|
| passed / failed | 0 / 2 | **2 / 2** | **0 / 2** |

The before failures are the base run's own assertions (the old
pins failing on current production), each with the exact shim
symptom quoted above.

### Touched files in full — `tests/test_social_content_pipeline_failures.py` + `tests/test_ws3p6_content_cell.py` (24 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 21 / 3 / 0 | **23 / 1 / 0** |

The before run was taken in a clean base worktree at
`804a21d3` (no stash — per the guard). The 1 remaining
failure after is the C2 leftover
(`test_scheduled_fire_posts_through_the_wired_poster`, the
other stale `publish()` fake — explicitly out of scope for
this slice, not touched).

### Social organ tests (49 files, slice-165 definition)

| | slice 209 after | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1022 / 14 / 1 (+1 error) | **1023 / 13 / 1 (+1 error)** | **1024 / 12 / 1 (+1 error)** |
| failure set | 14 + 1 error | s209-after minus exactly the 2 cluster tests, plus the timing flake (see below) | **s209-after minus exactly the 2 cluster tests** — plain after minus the flake only |

Plain run: 1194 s (~19m54s), single attempt, completed cleanly.
Isolated run: 1142 s (~19m01s), single attempt, completed cleanly.

Timing-flake note (observed in plain after, NOT one of the
46, NOT fixed here — the same flake slice 206 recorded):
`tests.test_presentation_phase3b.RunsTests::test_show_frames_the_ticket_or_says_so_plainly`
fired in the plain after-run only — `render_ticket` reads
`age_s: 334956.6` while the shown render reads `334956.7`,
the same 0.1 s rounding boundary between the two renders
slice 206 diagnosed. It passed in isolated after. It is
outside this slice's cluster, so it is recorded here, not
fixed; the isolated failure set is exactly s209-after minus
the 2 cluster tests.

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

## Ruff on the touched files

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_social_content_pipeline_failures.py` | clean | **clean** |
| `tests/test_ws3p6_content_cell.py` | 2 × UP017 (`timezone.utc`, lines 185/322, pre-existing) | **same 2 × UP017** (lines 186/323 — shifted by the edit, nothing new) |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pins assert queue
state, call counts and the durable `add` shape only — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-run as a gate; the full social runs above are the
regression cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s210/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s210/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s210/tmp`.

- Exit code: **0**, single attempt, ~417 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  no LLM provider configured (scripted mock provider);
  native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–209. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s210/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s210/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars showed in
this slice's final diff.)

## Census

Regen was needed after all: no `.py` file and no test was
added or removed (test count 53,322, test files 2,561,
unchanged), but the re-pins added 53 non-blank, non-comment
lines, moving `total_lines` 2,263,572 → 2,263,625 — and
`tests/test_stale_numbers.py` was already failing at base
(+20 drift from slices 208/209, which re-pinned in place
without regen). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: README
(3 spots) + `docs/SUITE_RUNTIME.md` updated to 2,263,625
non-blank lines, measured 2026-12-20 on
`feat/games-classes-improve-slice210`, in the same commit;
no `.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The remaining social-organ failures, by slice 209's leftover
table minus cluster D (fixed here): **12 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 8 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`), S6–S8 WhatsApp caption placement (`test_whatsapp_button_forms.py::MediaFormTests::test_menu_on_its_banner_rides_a_followup_list`, `test_video_note_keyboard_rides_a_native_followup`, `test_voice_note_keyboard_rides_a_native_followup`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Cluster C is now the largest remaining cluster at 1 — the
next natural slice is the remaining clusters C/G/H and the
singles, largest first; the presentation ticket-render timing
flake slice 206 recorded (fired again in this slice's plain
run) is still its own small follow-up.

## Files changed

- `tests/test_social_content_pipeline_failures.py` — D1
  re-pinned to the arm-before-state contract (zero
  queue.schedule calls, drafts stay in review; GoodSched
  half unchanged; file-top 518 note updated).
- `tests/test_ws3p6_content_cell.py` — D2 renamed in place
  and re-pinned to the neither-shape refusal, with a durable
  `add`-arm control half; (e) header + clock comments
  re-worded.
- `README.md` + `docs/SUITE_RUNTIME.md` — census regen
  (total_lines 2,263,572 → 2,263,625, measured 2026-12-20 on
  slice210).
- `docs/CAPS_SWEEP_SLICE210.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s210/` —
  `probe_d1.py` (base-production behaviour probe),
  `negctrl_plugin.py` (shim-bypass negative control),
  `failset.py` (junitxml extractor), `social_files.txt`
  (organ file list), `runs/` (`cluster_before/after/
  negctrl`, `touched_file_before/after` — the before run was
  taken in a clean base worktree at `804a21d3`, removed after
  use — `social_after/after_iso` + `*_failset.txt`,
  `neighbours9_after/after_iso` `.txt/.xml`), `ruff/` (base
  blobs + base/after outputs),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home/` +
  `iso_nmhome/` + `iso_home_n9/` + `iso_nmhome_n9/`
  (isolated pytest homes), `nm_home_doctor/` + `doctor_home/`
  (isolated doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the moved files), `tmp/`
  (pytest TMPDIR).
