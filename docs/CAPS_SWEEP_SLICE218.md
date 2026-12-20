# Caps sweep — slice 218: re-pin the weekly-content ensure dict to the current shape (S3)

## What this slice did

Closes single S3, the ensure-dict single from slice 206's triage —
`TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`
(`tests/test_mediaorgans_wiring.py:146`). The result dict gained
`already_scheduled` / `status` since the pin was written; the pin
asserted the old 3-key shape. The fix is test-only, at the pin:
both exact dicts are re-pinned to the current 5-key contract at
the same strength, and the idempotency half — which previously
pinned only `already_scheduled: True` — now pins the full
second-call dict too (`scheduled: False`, `status: "unchanged"`,
same `job_id`). No production code is touched; no assertion is
loosened. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s218`, base `81e8463f`
(slice 217 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s218/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

`ensure_weekly_content_jobs` (`nomorals/social/jobs.py:75-85`)
builds each status dict from `ensure_job`'s return:
`{"name", "scheduled": status == "created", "already_scheduled":
status != "created", "status": status, "job_id": id}`. The
`already_scheduled` / `status` keys are the deliberate contract —
the same 5-key shape is built by the sibling registrars
`ensure_social_metrics_jobs` and
`ensure_social_engagement_jobs` (`jobs.py:96`, `:117`), and the
`ensure_job` docstring (`nomorals/scheduler/ensure.py:197`)
specifies `status` as `created | updated | unchanged` with
`already_scheduled` (status != created) for registrar callers.
This is a stale pin, not a production bug: production is the
right side, the same verdict slice 206 gave the cluster-A pins.

Probe (`probe_s3.py`, same rig as the test) prints the exact
current shapes:

```
FIRST : [{'name': 'weekly content', 'scheduled': True,
          'already_scheduled': False, 'status': 'created',
          'job_id': '01MAA7QEJ3GEV89MH5KBTAA12N'}]
SECOND: [{'name': 'weekly content', 'scheduled': False,
          'already_scheduled': True, 'status': 'unchanged',
          'job_id': '01MAA7QEJ3GEV89MH5KBTAA12N'}]
same job_id: True
rows: 1
```

The second call's `status: "unchanged"` comes from the canonical
`Scheduler.ensure_job` unchanged branch
(`nomorals/agents/scheduler.py:2383-2388`, `status: "unchanged",
already_scheduled: True, scheduled: False`).

Reproduced alone on base: the test fails with the exact-dict
mismatch quoted in slice 206 —

```
At index 0 diff: {'name': 'weekly content', 'scheduled': True,
'already_scheduled': False, 'status': 'created',
'job_id': '01MAA7JDGQKASDNA4PP50Y2GJS'}
!= {'name': 'weekly content', 'scheduled': True,
'job_id': '01MAA7JDGQKASDNA4PP50Y2GJS'}
```

## Fix

Test-only, one test, `tests/test_mediaorgans_wiring.py`
(`test_ensure_registers_the_job_idempotently`, 11 insertions /
2 deletions):

- First-call pin: `{"name": "weekly content", "scheduled": True,
  "already_scheduled": False, "status": "created",
  "job_id": out[0]["job_id"]}` — the full dict exactly.
- Second-call pin: `{"name": "weekly content", "scheduled": False,
  "already_scheduled": True, "status": "unchanged",
  "job_id": out[0]["job_id"]}` — the full dict exactly, same job
  id, plus the existing `list_jobs` count pin (still 1 row).
- A comment on each pin records the contract source
  (`nomorals/social/jobs.py:75-85`, `ensure_job`'s
  created|updated|unchanged status) so the next reader knows
  the keys are deliberate.

No assertion loosened: every pin still asserts the whole dict
exactly; the expected value grew to the current contract, and
the second-call pin is strictly stronger than before (it used
to assert only `name` + `already_scheduled`).

## Before / after

### Target test

| | alone (before) | alone (after, 3×) | negative control |
|---|---|---|---|
| result | **fail** — exact-dict mismatch (`:167`) | **pass** 3/3 | **fail** — base pin re-fails |

Negative control: the base blob of the file (`git show
81e8463f:tests/test_mediaorgans_wiring.py`, copied to a scratch
copy, never `git stash`) was put in place of the fixed file and
the test re-run — it fails on the same `:167` dict mismatch
(`s3_negctrl.xml`). The fixed file was then restored and the
diff re-verified as exactly the fix (11 insertions / 2
deletions). The pins test the current shape, not the test
alone: with the old pin the test fails, with the new pin it
passes, and the probe above shows the pinned values are what
production actually returns.

### Touched file in full — `tests/test_mediaorgans_wiring.py` (30 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 29 / 1 | **30 / 0** |

The 1 before-failure is S3. No cluster-F test flips in either
direction — the three cluster-F tests (fixed by slice 208)
pass before and after, and the whole file is green after.

### Social organ tests (49 files, slice-165 definition)

| | slice 217 after (plain #1) | after plain #1 | after plain #2 | after isolated |
|---|---|---|---|---|
| collected | 1038 | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1032 / 4 / 1 (+1 error) | **1028 / 9 / 1 (+1 error)** | **1028 / 9 / 1 (+1 error)** | **1028 / 9 / 1 (+1 error)** |
| failure set | 4 + 1 error | **s217-after minus exactly S3, plus the 6 trendops-flake tests** | **identical to plain #1** | **identical to plain #1** |

Plain #1: 1077 s (~17m57s), single attempt. Plain #2: 1028 s
(~17m09s), single attempt. Isolated: 1184 s (~19m44s), single
attempt. No run was killed by a restart.

The failure-set diff against slice 217's plain-#1 after-set is
exactly one line out (S3) and six lines in (the trendops flake,
below) — nothing else moves in either direction. Plain #2 and
isolated are byte-identical to plain #1 modulo the failset
extractor's path header line.

### Observed, not one of the slice's failures: the trendops render-QA flake (6 tests)

All three after-runs (plain #1, plain #2, isolated) carry the
same 6 extra failures slice 217 recorded, absent from slice
217's plain #1:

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
here, not fixed — its own follow-up, as slice 217 left it.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated (retry) |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

Service-restart note: the first attempt ran plain and isolated
back-to-back in one command; the plain half completed cleanly
(exit 0, 250 tests) and the isolated half was killed by a
runtime restart before it produced any output (4-byte partial
log, no junitxml). Per the guard it was retried once from
scratch (partial outputs deleted first) and the retry completed
cleanly; the retry is the isolated run reported above. Both
attempts are reported here honestly; no partial run is reported
as complete.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_mediaorgans_wiring.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the re-pins assert dict
shapes only — so `tests/test_no_direct_clock.py` needs no
re-pin and was not re-pinned. Its state is exactly its base
state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s218/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s218/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s218/tmp`.

- Exit code: **0**, single attempt, ~237 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock
  provider; native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–217. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s218/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 11 test files into the real home — the failure telemetry
`~/.nomorals/failures/museum.json` and ten generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav` (same shape
as slice 217). Per the slice-57 lesson, all 11 were moved (not
deleted) to `~/workspace/cap-sweep-scratch/s218/realhome_leaked/`.
Final diff vs the before snapshot: nothing — the real home is
exactly as it was. (No `claims.db-shm` / `claims.db-wal`
sidecars appeared in the file diff this time.)

## Census

Regen was required: the fix adds net +3 non-blank,
non-comment lines to the test file, so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs`
(`'2,263,723 non-blank' not found`, README still pinned
2,263,720). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,720 → **2,263,723** (+3), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice218`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

S3 is now closed. The remaining social-organ failures, by slice
217's leftover table minus S3: **3 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| Singles | 1 | S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Adjacent defects recorded by slice 211, not fixed here:

- `tests/test_gapfix_music_engine_v2.py::TestOneMessageDelivery::test_version_send_is_one_message_card`
  and `::test_text_card_never_blocks_audio` — stale fancy-glyph
  pin (the card renders in fancy glyphs, the pin asserts a
  plain-ASCII substring). Not in the social organ set.
- The Baileys burst-guard durable state: the default relative
  outbox `data/chat/outbox` shares one
  `whatsapp_baileys_guard.json` across pytest processes, so rapid
  successive runs flake WhatsAppAdapter tests on the 5-in-60s
  guard. The test rig needs an isolated outbox or a guard reset
  in the fixture.

Slice 212's ratchet-drift note, unchanged:
`tests/test_no_direct_clock.py` fails at base on
`tests/test_games_economy_branch.py` (11 direct clock reads vs
baseline 9) — a later slice owns that drift.

Adjacent defect found by slice 213, not fixed here:

- `tests/test_gapfix192_double_reply.py::test_bot_present_game_no_room_one_reply_bot_only`
  — fails alone at base: the /game failover answers with a
  `read go 8d4f0507a7de` document instead of the game list
  (`'games — start one with /game' not found`). Not in the
  social organ set; a different mechanism from S5.

Newly observed this slice, recorded not fixed (see above):

- The trendops render-QA flake (6 tests): the 2.0 s cut's
  measured ratio sits at 1.42 against the 1.8 threshold, so
  `qa["status"]` reads `fail` in most runs and `pass` in some.
  Fires in plain and isolated alike; reproduces standalone.
  A later slice owns the threshold/fixture fix.

Observed while verifying S3's producer, not fixed here (outside
the slice's one-item scope — same stale-pin family, different
file, not in the social organ set):

- `tests/test_ws3p1_measurement_spine.py::TestEnsureJobs::test_metrics_job_registers_routine_and_idempotent`
  and `::test_weekly_content_ensure_untouched` — both pin the
  same pre-`already_scheduled`/`status` exact-dict shape on the
  sibling registrars (`ensure_social_metrics_jobs`,
  `ensure_weekly_content_jobs`) and both fail alone on this base
  with the same dict mismatch. The re-pin shape is the one this
  slice establishes; a later slice owns those two tests.

## Files changed

- `tests/test_mediaorgans_wiring.py` — the S3 test's first- and
  second-call pins re-pinned to the current 5-key dict shape
  (11 insertions / 2 deletions).
- `README.md` — census re-pin, 3 spots (2,263,723 lines;
  branch slice218).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice218).
- `docs/CAPS_SWEEP_SLICE218.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s218/` —
  `probe_s3.py` (ensure return-shape probe),
  `test_mediaorgans_wiring_base.py` /
  `test_mediaorgans_wiring_fixed.py` (negative-control copies),
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (social plain #1/#2 +
  isolated + neighbours + file before/after + s3 before/after/
  negctrl + stale + ratchet `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 11 moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
