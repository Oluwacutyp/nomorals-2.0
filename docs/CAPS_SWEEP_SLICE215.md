# Caps sweep — slice 215: clear the leaked LinkedIn builder so the unwired test refuses in words

## What this slice did

Closes cluster H, the last isolation-order failure from slice 206's
triage — and the only social-organ failure that was order-dependent.
`test_linkedin_unwired_refuses_in_words` passed alone but failed in
the social set because a process-global connector builder installed
by `build_context` outlived the context that owned its database: the
adapter took the stale-builder path and its call raised "database is
closed" instead of the unwired refusal. The fix is at cause, in
production: the builder is tagged with the context that installed it,
and `AgentContext.close()` clears it when that context's database is
closed — so the adapter refuses as unwired again. No test is touched.
No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s215`, base `b0dd9b7d`
(slice 214 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s215/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

The chain, read from the code and then proven by bisection:

1. `build_context` installs the process-global `_BUILDER`
   (`nomorals/agents/context.py:594`, via
   `wire_linkedin_social_adapter`, `nomorals/connectors/wiring.py:99-117`).
   The installed builder is a closure over that context: each call
   opens the vault from `context.db`
   (`nomorals/accounts/vault.py` via `open_vault`) and returns a
   fresh native LinkedIn connector.
2. Nothing cleared it. `LinkedInAdapter._connector`
   (`nomorals/social/adapters/linkedin.py:71-76`) takes
   `self._builder or _BUILDER`, so any adapter built with
   `connector_builder=None` — exactly what
   `test_linkedin_unwired_refuses_in_words` constructs — follows
   the installed global.
3. The installing context's `tearDown` closes its database
   (`Database._closed`, `nomorals/storage/db.py:566-568`, raising
   `StorageError("database is closed")` on any later use,
   `:494`). The next call through the stale builder raises that
   inside `open_vault`, and the adapter words it as
   `"linkedin connector could not be opened: database is closed"`
   instead of the unwired refusal.

### Culprit test (bisected, not assumed)

The test passes alone in a fresh process and passes in its own
file (25/25 at base). Bisection over the 41 files that precede it
in the social set:

- Files 1–21 + H1: **H1 fails** with the exact triaged text
  (`bisect_half1`, ~8m46s).
- `tests/test_board_button_taps.py` alone + H1: **H1 fails**
  (`bisect_board`, 41 tests + H1).
- First `_Rig` test alone + H1: **H1 fails**
  (`bisect_first`, 2 tests, "database is closed" ×2).

Culprit:
`tests/test_board_button_taps.py::CareersTapTests::test_board_harvest`
— the first `_Rig` test in the set. Its `setUp` calls
`build_context(settings, with_executor=False, with_tools=False)`
(`:95-96`, installing the global builder) and its `tearDown` calls
`self.context.close()` (`:115`, closing the database). Every
`_Rig` test in that file does the same, so the first one is enough
to poison the process for H1; the other 11 `build_context` call
sites in the social set (draft_button_taps, slice16, social_sweep,
step9_bots, telegram_dm_loop, trendops ×3, ws3p2_draft_review,
gapfix_task_identities, d15_delivery_records) install the same way.

## Fix decision: at cause, not test-side

Slice 206 offered two shapes: clear the builder in the test
(`set_connector_builder(None)`) or scope the builder per context.
The test-side clear would have fixed H1, but the leak is real
production state: any context built and closed in a long-lived
process — the partner runtime's own lifecycle, a CLI session, a
test process — leaves a builder that can only raise a confusing
error, and the next adapter built unwired would misreport a dead
connector as a vault failure. The at-cause fix is small and safe,
so it wins:

- `nomorals/connectors/wiring.py`: the installed builder is tagged
  with its context (`_builder._linkedin_context = context`, `:113`),
  and a new `clear_linkedin_social_adapter(context)` helper
  (`:121-147`) clears the installed builder only when it is tagged
  with that very context — a newer context's builder is left alone.
- `nomorals/agents/context.py`: `AgentContext.close()` (`:187`),
  inside the `if self.owns_db:` branch right after `self.db.close()`,
  calls the helper best-effort (`:229-230`, lazy import mirroring
  the existing `build_context` import, debug-logged on failure).

Guards that keep it safe:

- The clear runs only when this close actually closes the db
  (`owns_db`): a context sharing a db it does not own leaves a
  still-valid builder installed. Children (`owns_db=False`) never
  clear. A close of an older context never clears a newer
  context's builder (identity check on the tag).
- Production never closes the process context mid-run except at
  shutdown, where clearing is harmless.
- No test relies on the stale builder: the only
  `LinkedInAdapter()` constructions outside
  `test_ws3p3_platform_truth.py` are structural checks
  (`test_ws3p8_engagement_loop.py:586`,
  `adapter_supports_engagement`; `test_linkedin_metrics_not_overridden`,
  `.metrics` identity) — neither posts through the global builder.
  The full social + neighbours runs below are the regression cover.

## Fix (file:lines)

- `nomorals/connectors/wiring.py:113` — tag the builder with its
  context; `:121-147` — `clear_linkedin_social_adapter`;
  `:22` — `__all__` gains the helper.
- `nomorals/agents/context.py:229-230` — `close()` clears its own
  builder after closing its db.
- 2 files, 43 insertions / 1 deletion (before the ruff wrap fix;
  final diff 42 insertions / 1 deletion — see Ruff).

No test file is touched; H1 passes unmodified.

## Before / after

### Target test

| | alone | in its file | in the set (files 1–21 + H1) |
|---|---|---|---|
| before | **pass** (1/1) | **pass** (25/25) | **fail** — `'not wired in this process' not found in 'linkedin connector could not be opened: database is closed'` |
| after | **pass** (1/1) | **pass** (25/25) | **pass** (minimal repro: culprit + H1, 2/2) |

Negative control: the fixed `wiring.py` and `context.py` were
saved to scratch, the base blobs were written over them with
`git show b0dd9b7d:<file>` (never `git stash`), and the minimal
repro (culprit + H1) was re-run — **H1 fails again with the
identical "database is closed" text**. The fixed files were then
copied back and the diff re-verified as exactly the two-file
change. The pins test the leak, not the test.

### Touched files in full — `test_ws3p3_platform_truth.py` + `test_board_button_taps.py` (66 tests)

| | before | after (final code) |
|---|---|---|
| passed / failed / skipped | 66 / 0 / 0 (file before-run 25/25; board file was already 41/41 green) | **66 / 0 / 0** |

### Social organ tests (49 files, slice-165 definition)

| | slice 214 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1029 / 7 / 1 (+1 error) | **1030 / 6 / 1 (+1 error)** | **1030 / 6 / 1 (+1 error)** |
| failure set | 7 + 1 error | **s214-after minus exactly H1** (diff is the one H1 line) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) and s214-after minus exactly H1 |

Plain run: 1150 s (~19m10s), second attempt (see attempt notes).
Isolated run: 1194 s (~19m54s), second attempt (see attempt
notes). Counts are from the junitxml (the plain `.txt` ends on
the short FAILED summary with no trailing totals line; the xml
is authoritative). No test flips in either direction; the
remaining failure set is exactly slice 214's 6 + 1 error (G ×2,
S1–S4, + the `NM_TEST_TMPDIR` error).

Attempt notes (reported honestly; no partial run is reported as
complete):

- Plain, attempt 1: killed by me ~2m24s in. The run had started
  before the ruff re-wrap edit (one import line, same statement),
  and the after-run must test the exact committed code, so it was
  stopped early and restarted from scratch as `after_plain2`,
  which is the run reported above.
- Isolated, attempt 1: never started — the service restarted at
  launch; the log was 0 bytes, no pytest process ever ran, no
  junitxml. It ran no tests, so it is not a partial run; the
  retry (`after_iso`) is the isolated run reported above.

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

## Ruff on the touched files

Base blob vs after, per file (base read via `--stdin-filename`
so the test-file import rules apply; production files checked
directly from inside the worktree):

| file | base | after |
|---|---|---|
| `nomorals/agents/context.py` | clean | **clean** (after one fix — see below) |
| `nomorals/connectors/wiring.py` | clean | **clean** |

First after-check flagged one I001 on `context.py:229`: the
multi-line import wrap was unsorted. It was re-wrapped to the
single line ruff suggests; the re-check is clean. The wrap cost
one non-blank line, which moved the census by −1 — re-pinned (see
Census).

## Clock ratchet

No clock reads added or removed — the fix tags a builder and
clears a global on close — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state after the fix
is exactly its base state: it fails only on the pre-existing
drift — `tests/test_games_economy_branch.py: 11 direct clock
reads, above baseline 9` — slice 212's note, out of scope for
this slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s215/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s215/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s215/tmp`.

- Exit code: **0**, single attempt, ~231 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`, `disk: 56.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–214. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s215/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s215/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds non-blank, non-comment lines,
so `tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs`
(`'2,263,676 non-blank' not found`, README still pinned
2,263,646). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py` (twice —
the second run after the ruff single-line wrap, which cost one
line): total lines 2,263,646 → **2,263,675** (+29 net: +30 from
the fix, −1 from the wrap), lines in `nomorals/` 1,472,293 →
**1,472,322**. Test functions 53,322, test files 2,561, total
files 5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice215`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit. `tests/test_stale_numbers.py` **7/7**
after.

## Leftovers

Cluster H is now closed. The remaining social-organ failures,
by slice 214's leftover table minus H1 (fixed here):
**6 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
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

- `nomorals/connectors/wiring.py` — builder tagged with its
  context; `clear_linkedin_social_adapter` added (34 insertions
  / 1 deletion).
- `nomorals/agents/context.py` — `close()` clears its own
  LinkedIn builder after closing its db (9 insertions).
- `README.md` — census re-pin, 3 spots (2,263,675 /
  1,472,322 lines; branch slice215).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice215).
- `docs/CAPS_SWEEP_SLICE215.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s215/` —
  `h1_alone_before/after` + `file_before` `.txt/.xml`,
  `bisect_half1/board/first` `.txt/.xml` (culprit bisection),
  `h1_fix_minimal` + `h1_negctrl` `.txt/.xml`,
  `fixed_wiring.py` / `fixed_context.py` (fixed files saved for
  the negative-control restore), `touched_after` /
  `touched_after_final` `.txt/.xml`, `stale_after` /
  `stale_after_regen` / `stale_after_regen2` `.txt/.xml`,
  `ratchet_after.xml`, `regen_after.txt` / `regen_after2.txt`,
  `run_social.sh` / `run_n9.sh` (repeat runners), `failset.py`
  (junitxml extractor), `social_files.txt` (organ file list),
  `runs/` (`social_after_plain2/after_iso` + `*_failset.txt`,
  `neighbours9_after_plain/after_iso` `.txt/.xml`),
  `ruff/` (base blobs + base/after/after2 outputs),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 7 moved files), `tmp/` (pytest TMPDIR).
