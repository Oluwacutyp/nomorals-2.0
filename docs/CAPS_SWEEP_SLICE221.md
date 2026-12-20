# Caps sweep — slice 221: re-pin the sibling-registrar ensure dicts to the current shape

## What this slice did

Closes the two `TestEnsureJobs` singles from slice 218's observed list —
`tests/test_ws3p1_measurement_spine.py::TestEnsureJobs` ×2
(`test_metrics_job_registers_routine_and_idempotent`,
`test_weekly_content_ensure_untouched`). Both pin the same stale
pre-`already_scheduled`/`status` exact-dict shape on the sibling
registrars (metrics / weekly-content) and fail alone on this base with
the same dict mismatch slice 218 fixed for the weekly-content
registrar in `tests/test_mediaorgans_wiring.py`. The fix is test-only,
at the pins: all three exact dicts are re-pinned to the current 5-key
contract at the same strength, and the idempotency half — which
previously pinned only `name` + `already_scheduled` — now pins the
full second-call dict too (`scheduled: False`, `status: "unchanged"`,
same `job_id`). No production code is touched; no assertion is
loosened. No other queue item touched.

These tests are NOT in the 49-file social organ set, so the social
counts do not move in this slice — the social verification below is
the unchanged-expectation check (1034 / 2 / 1 (+1 error)).

Worktree `~/workspace/nomorals-2.0-gc-s221`, base `e8e77eff`
(slice 220 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s221/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

`ensure_social_metrics_jobs` (`nomorals/social/jobs.py:88-98`) and
`ensure_weekly_content_jobs` (`nomorals/social/jobs.py:75-85`) build
each status dict from `ensure_job`'s return:
`{"name", "scheduled": status == "created", "already_scheduled":
status != "created", "status": status, "job_id": id}`. The
`already_scheduled` / `status` keys are the deliberate contract —
the same 5-key shape is built by all three sibling registrars
(including `ensure_social_engagement_jobs`, `jobs.py:101-117`), the
`ensure_job` docstring (`nomorals/scheduler/ensure.py:197`)
specifies `status` as `created | updated | unchanged` with
`already_scheduled` (status != created) for registrar callers, and
slice 218 already pins this exact shape for the weekly-content
registrar in `tests/test_mediaorgans_wiring.py:167-173` (first call)
and `:188-193` (second call). This is a stale pin, not a production
bug: production is the right side, the same verdict slice 206 gave
the cluster-A pins.

Reproduced alone on base: both tests fail with the exact-dict
mismatch —

```
At index 0 diff: {'name': 'social metrics refresh', 'scheduled': True,
'already_scheduled': False, 'status': 'created',
'job_id': '01MAAKC1YYEXZ6HZPH3947XZ1B'}
!= {'name': 'social metrics refresh', 'scheduled': True,
'job_id': '01MAAKC1YYEXZ6HZPH3947XZ1B'}
```

```
At index 0 diff: {'name': 'weekly content', 'scheduled': True,
'already_scheduled': False, 'status': 'created',
'job_id': '01MAAKC6BMWTBNVAESCC8B6Z3T'}
!= {'name': 'weekly content', 'scheduled': True,
'job_id': '01MAAKC6BMWTBNVAESCC8B6Z3T'}
```

## Fix

Test-only, two tests, `tests/test_ws3p1_measurement_spine.py`
(17 insertions / 2 deletions):

- `test_metrics_job_registers_routine_and_idempotent` first-call pin:
  `{"name": "social metrics refresh", "scheduled": True,
  "already_scheduled": False, "status": "created",
  "job_id": out[0]["job_id"]}` — the full dict exactly.
- Same test's second-call pin: `{"name": "social metrics refresh",
  "scheduled": False, "already_scheduled": True,
  "status": "unchanged", "job_id": out[0]["job_id"]}` — the full
  dict exactly, same job id, plus the existing `list_jobs` count
  pin (still 1 row). Strictly stronger than before (it used to
  assert only `name` + `already_scheduled`).
- `test_weekly_content_ensure_untouched` pin: `{"name": "weekly
  content", "scheduled": True, "already_scheduled": False,
  "status": "created", "job_id": out[0]["job_id"]}` — the full dict
  exactly. This test has no second call to pin.
- A comment on each pin records the contract source
  (`nomorals/social/jobs.py:88-98` / `:75-85`, `ensure_job`'s
  created|updated|unchanged status, and the sibling pin in
  `tests/test_mediaorgans_wiring.py:167-173`) so the next reader
  knows the keys are deliberate.

No assertion loosened: every pin still asserts the whole dict
exactly; the expected values grew to the current contract.

## Before / after

### Target tests

| | alone (before) | alone (after, 3×) | negative control |
|---|---|---|---|
| result | **fail 2/2** — exact-dict mismatch (`:159`, `:186`) | **pass 2/2 in all 3 runs** | **fail 2/2** — base pin re-fails |

Negative control: the base blob of the file (`git show
e8e77eff:tests/test_ws3p1_measurement_spine.py`, copied to a scratch
copy, never `git stash`) was put in place of the fixed file and the
tests re-run — both fail on the same dict mismatches
(`two_negctrl.xml`). The fixed file was then restored and the diff
re-verified as exactly the fix (17 insertions / 2 deletions). The
pins test the current shape, not the test alone: with the old pin
the tests fail, with the new pin they pass, and the failure output
above shows the pinned values are what production actually returns.

### Touched file in full — `tests/test_ws3p1_measurement_spine.py` (18 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 15 / 3 | **17 / 1** |

The 2 before-failures that move are the slice's two tests. The 1
remaining failure before AND after is
`TestJobEndToEnd::test_tool_registered_and_directly_callable`
(`Err(policy.denied: actor 'system' lacks 'net.out')` — the
registry call is denied by the network policy in this cell; fails
standalone too, at base and after). It is pre-existing, unrelated
to the ensure dicts, and out of this slice's one-item scope —
recorded here as an observed leftover, not fixed.

### Social organ tests (49 files, slice-165 definition)

| | slice 220 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1034 / 2 / 1 (+1 error) | **1034 / 2 / 1 (+1 error)** | **1034 / 2 / 1 (+1 error)** |
| failure set | 2 + 1 error | **identical to slice 220's after-set** | **identical to plain after** |

Plain: 996 s (~16m36s), single attempt. Isolated: 1374 s (~22m54s),
single attempt — slower than plain because it overlapped the
neighbours plain/isolated runs and the doctor run on this 1.5-CPU
cell; results are unaffected. No run was killed by a restart.

The failure-set diff against slice 220's plain after-set is empty —
nothing moves in either direction, as expected: the two fixed tests
are not in the organ set.

Remaining failures in the set (2 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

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

Plain: 240 s (~4m00s), single attempt. Isolated: 296 s (~4m56s),
single attempt.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_ws3p1_measurement_spine.py` | clean | **clean** |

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
(`/home/hatch/workspace/cap-sweep-scratch/s221/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s221/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s221/tmp`.

- Exit code: **0**, single attempt, ~302 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock
  provider; native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–220. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s221/doctor.log`.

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
as slices 218–220). Per the slice-57 lesson, all 6 were moved
(not deleted) to `~/workspace/cap-sweep-scratch/s221/realhome_leaked/`.
Final diff vs the before snapshot: nothing — the real home is
exactly as it was. (No `claims.db-shm` / `claims.db-wal`
sidecars appeared in the file diff this time.)

## Census

Regen was required: the fix adds net +4 non-blank,
non-comment lines to the test file, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs`
(`'2,263,735 non-blank' not found`, README still pinned
2,263,731). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,731 → **2,263,735** (+4), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice221`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The two `TestEnsureJobs` tests are now closed. The remaining
social-organ failures: **2 failures + 1 error** (G ×2 and the
`NM_TEST_TMPDIR` error — see the social table above).

Adjacent defects recorded by earlier slices, not fixed here:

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

Newly observed this slice, recorded not fixed (see above):

- `tests/test_ws3p1_measurement_spine.py::TestJobEndToEnd::test_tool_registered_and_directly_callable`
  — fails alone at base and after: the registry call returns
  `Err(policy.denied: actor 'system' lacks 'net.out')`. Same file
  as this slice's tests, different mechanism (network policy, not
  an ensure-dict pin). A later slice owns it.

## Files changed

- `tests/test_ws3p1_measurement_spine.py` — the two `TestEnsureJobs`
  pins re-pinned to the current 5-key dict shape, second-call pin
  strengthened to the full dict (17 insertions / 2 deletions,
  comments included).
- `README.md` — census re-pin, 3 spots (2,263,735 lines;
  branch slice221).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice221).
- `docs/CAPS_SWEEP_SLICE221.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s221/` —
  `test_ws3p1_measurement_spine_base.py` /
  `test_ws3p1_measurement_spine_fixed.py` (negative-control copies),
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (social plain + isolated +
  neighbours + file before/after + two before ×1 / after ×3 /
  negctrl + stale + ratchet `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after outputs),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/` +
  `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
