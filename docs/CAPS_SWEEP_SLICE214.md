# Caps sweep — slice 214: add identity to the other stale publish() fake

## What this slice did

Closes C2, the last of cluster C (stale fake `publish()` signatures)
from slice 206's triage — and the last of cluster C altogether
(C1 was fixed in slice 207 as the masked defect of the stamp fix).
The test double `_FakeManager.publish` in
`tests/test_ws3p6_content_cell.py` predates the `identity`
parameter production's `SocialManager.publish` accepts and
`drafts.py:978` passes, so the scheduled-fire test died with a
`TypeError` before ever posting. The fix is the same shape as
slice 207's C1 fix: add `identity: Any = None` to the fake. No
production code is touched. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s214`, base `8d1e262b`
(slice 213 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s214/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

Production's `SocialManager.publish`
(`nomorals/social/manager.py:205-217`) accepts `identity: Any =
None` (keyword-only, after `confirmation`), and
`post_scheduled_draft` (`nomorals/social/drafts.py:976`) passes
it through:

```python
outcome = manager.publish(content, platforms=platforms or None,
                          actor=actor, confirmation=confirmation,
                          identity=identity, **extra)
```

The test double in `tests/test_ws3p6_content_cell.py:387-388`
predates the parameter:

```python
def publish(self, content, platforms=None, actor="user",
            confirmation=""):
```

## Reproduction (pristine base)

`tests/test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster`
alone at base: **fail**, exactly the triaged error, no other cause:

```
nomorals/social/drafts.py:976: TypeError
E  TypeError: _FakeManager.publish() got an unexpected keyword
argument 'identity'
```

## Fix

Test-only, one line (`tests/test_ws3p6_content_cell.py:388`,
1 insertion / 1 deletion), the same shape as slice 207's C1 fix
in `tests/test_ws3p2_draft_review.py:87-89`:

```python
def publish(self, content, platforms=None, actor="user",
            confirmation="", identity: Any = None):
```

`Any` is already imported in this file (`:28`), so no import
change. The parameter is added on the existing continuation
line, so no line is added or removed and no census count moves.

Identity is accepted but not recorded in `self.published` — the
same recording shape as C1's fake, and the right one here: the
test asserts `manager.published == [("post me at six", ["x"])]`,
the `(content, platforms)` pair it reads, and the identity
flowing through this path is `None` anyway
(`post_scheduled_draft`'s own default, `drafts.py:886`), so
there is nothing for the test to read identity from. No
production code touched.

## Other fakes in the same file (checked, step 3)

Grepped the file's fakes against the real signatures they
double; nothing else is stale-and-failing:

- `_FakeCalendarPipeline.plan` / `.run` — match the real
  `ContentCalendar.plan` / `.run`
  (`nomorals/media/contentops/pipeline.py:736,753`) shapes
  (`platforms`, `style`).
- `_FakeLedger.record(**kwargs)` and `_FakeYouTube.publish(...,
  **kwargs)` — open kwargs, cannot go stale this way.
- `_FakeUnifiedScheduler` — `register_action` /
  `schedule_once`, the shape `schedule_post` calls; the
  scheduled-fire tests pass through it.
- The other `_FakeManager` user,
  `test_post_scheduled_draft_names_its_states`, errors out
  before `publish` is ever reached (draft not in review).

The file's only failure at base was C2, so no other stale fake
is failing in this file and none is recorded as a new leftover.

## Before / after

### Target test alone

| | before | after | negative control (base fake restored via `git show`, never `git stash`) |
|---|---|---|---|
| `test_scheduled_fire_posts_through_the_wired_poster` | fail (`TypeError: ... 'identity'`) | **pass** | **fail, same `TypeError` at `drafts.py:976`** |

The negative control: the fixed file was saved to scratch,
the base blob was written over the test file with `git show
8d1e262b:tests/test_ws3p6_content_cell.py`, the single test was
re-run (fails with the identical `TypeError`), then the fixed
file was copied back and the diff re-verified as exactly the
one-line change; the restored file re-passes (1/1).

### Own test file — `tests/test_ws3p6_content_cell.py` (16 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 15 / 1 / 0 | **16 / 0 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 213 after (isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1028 / 8 / 1 (+1 error) | **1029 / 7 / 1 (+1 error)** | **1029 / 7 / 1 (+1 error)** |
| failure set | 8 + 1 error | **s213-after minus exactly C2** (diff is the one C2 line) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and s213-after minus exactly C2 |

Plain run: 1033 s (~17m13s), single attempt, completed cleanly.
Isolated run: 1171 s (~19m31s), single attempt, completed
cleanly. No test flips in either direction; the failure set is
exactly slice 213's 7 + 1 error in both runs (G ×2, H, S1–S4,
+ the `NM_TEST_TMPDIR` error).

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
| skip | `test_9_boomplay_search_live` | same |

## Ruff on the touched file

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_ws3p6_content_cell.py` | 2 errors (UP017 `datetime.UTC` alias, `:186` and `:323`) | **2 errors, identical** |

No new ruff finding from this slice; the two UP017s are
pre-existing and untouched.

## Clock ratchet

No clock reads added or removed — the fix is a parameter on a
fake — so `tests/test_no_direct_clock.py` needs no re-pin and
was not re-pinned. Its state after the fix is exactly its base
state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s214/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s214/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s214/tmp`.

- Exit code: **0**, single attempt, ~230 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`, `disk: 56.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–213. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s214/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s214/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

No regen: this slice adds/removes no `.py` file and no test,
and the one-line fix adds no non-blank, non-comment line (the
parameter joins the existing continuation line), so no count
moved. `tests/test_stale_numbers.py` **7/7** at base and **7/7**
after.

## Leftovers

Cluster C is now closed. The remaining social-organ failures,
by slice 213's leftover table minus C2 (fixed here):
**7 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 4 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`) |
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

## Files changed

- `tests/test_ws3p6_content_cell.py` — C2 fixed: `identity:
  Any = None` added to `_FakeManager.publish` (1 insertion /
  1 deletion, same line).
- `docs/CAPS_SWEEP_SLICE214.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s214/` —
  `c2_before/after` + `c2_negctrl` `.xml`, `file_before/after`
  `.txt/.xml`, `stale_before/after.xml`, `ratchet_after.xml`,
  `run_social.sh` / `run_n9.sh` (repeat runners), `failset.py`
  (junitxml extractor), `social_files.txt` (organ file list),
  `fixed_test_file.py` (the fixed test file, saved for the
  negative-control restore), `runs/` (`social_after_plain/
  after_iso` + `*_failset.txt`, `neighbours9_after_plain/
  after_iso` `.txt/.xml`), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 7 moved files), `tmp/` (pytest TMPDIR).
