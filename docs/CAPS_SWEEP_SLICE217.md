# Caps sweep — slice 217: fix the resume-mints-unresolvable-identity store split (S2)

## What this slice did

Closes single S2, the resume-identity single from slice 206's
triage — `SpawnIdentityTests::test_resume_mints_a_fresh_identity`
(`tests/test_gapfix_task_identities.py:147`). The diagnosis turns
out to be the opposite of the triage's first guess: there is **no
store split**. `resume` mints the fresh identity into exactly the
store the test reads (same instance, same SQLite file); the
identity is then retired ~6 ms later by `_finalize`, because the
test's own scripted resumed worker returns `ok` instantly and the
run is already `completed` — and its identity correctly retired
under the "no live identity outlives its task" contract — before
`resume()` even returns. The test asserted "live while the task
runs" about a run that was no longer running. The fix is
test-side, at the script: the resumed worker now blocks on an
event (the same shape `test_spawn_mints_task_identity` already
uses), so the resumed run is genuinely live at the assertion, and
a `status == "running"` pin nails the premise the old test only
assumed. No production code is touched; no assertion is loosened
— every original assertion stays, one pin is added, and the test
now also proves the resumed identity retires on completion.
No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s217`, base `a8613c95`
(slice 216 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s217/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (diagnosed on pristine base before any edit)

`SpawnIdentityTests::test_resume_mints_a_fresh_identity` failed
with `assertIsNotNone(store.get(resumed.identity_id))` —
`unexpectedly None`, while `resumed.identity_id.startswith("ident_")`
passed. Reproduced alone 5/5 on base, and as the only failure in
the full test file (11 passed / 1 failed).

### Diagnosis (probe `probe_s2.py`, `probe_thread.py`)

The mint lands in the test's store; the retirement is what
removes it. The probe logged every `IdentityStore.create` /
`remove` / `get` with the store instance id, and the manager
itself confirms the identity of the store:

```
test store id: 123909929708400  path: .../tmp/nm-ident46-f_xil0_e.db
manager._identity_store is test store: True
spawned identity: ident_9aa0bbdb50
after wait: status= failed  store.get(old)= None
resumed identity: ident_f6444b93d5
resumed is fresh: True
IMMEDIATE store.get(resumed) -> None
run status right now: completed
store.list() ids: []
```

Timeline (monotonic, all on the same store id
`123909929708400`, SQLite-backed, `port=False`):

```
0.0000s  MainThread  store.create -> ident_9aa0bbdb50   (spawn)
0.0030s  MainThread  store.remove(ident_9aa0bbdb50)      (finalize, failed)
0.0036s  MainThread  store.get(ident_9aa0bbdb50) -> None
0.0055s  MainThread  store.create -> ident_f6444b93d5   (resume)
0.0120s  MainThread  store.remove(ident_f6444b93d5)      (finalize, completed)
0.0123s  MainThread  store.get(ident_f6444b93d5) -> None (the test's line 147)
```

The chain, with file:lines:

- `resume` (`nomorals/agents/delegation_manager.py:972`) mints
  via `_mint_identity` (`:1014`, `:581`), which calls
  `self._get_identity_store()` (`:558`): an explicit store wins,
  so it returns `self._identity_store` — the very store the test
  passed to the `DelegationManager` constructor
  (`tests/test_gapfix_task_identities.py:50-53`). `store.create`
  (`nomorals/agents/identities.py:162`) inserts the row into that
  store's SQLite file. There is no second store instance, no
  second backing file, no second table: every create/remove/get
  in the timeline carries the same store id.
- `resume` then `_submit`s the worker (`:1021`,
  `_submit` `:743`). The fake's second scripted outcome was
  `("ok", {"done": True})` — it returns at once. The worker runs
  on a `delegate-N` thread (`_UnboundedExecutor.submit`,
  `:314-353`), the future completes, and because the future is
  already done when `add_done_callback` runs,
  `concurrent.futures` invokes `_on_done` **synchronously on the
  submitting (main) thread** — confirmed by `probe_thread.py`:
  `_execute on: delegate-1`, `_on_done on: MainThread`,
  `_finalize on: MainThread`.
- `_finalize` (`:837`) settles the run to `completed` and retires
  the identity (`:905`, `_retire_identity` `:608` →
  `store.remove`) — the deliberate contract, stated on the test
  file's own docstring and on `_mint_identity`'s callers: no live
  identity outlives its task (`test_identity_retired_when_task_completes`
  pins exactly this for spawn).
- So by the time `resume()` returns, the run's status is already
  `completed` (probe: `resume returned … status now: completed`)
  and the fresh identity is legitimately retired. The test's
  line-147 assertion assumes a live run; its own script made
  that false.

Verdict: **test-side bug, not a production bug.** The production
path is genuinely correct — the mint resolves via the store the
test (and production callers) read, while the run is live, and
retires exactly when the run ends. The slice brief's proviso
applies: the test is fixed to the store `resume` actually writes
— which is the store it already reads — by making the resumed
run actually be running when the live-identity assertion executes.
No production change is needed, and none is made: changing
production (e.g. delaying retirement, or deferring finalization)
would break the no-live-identity-outlives-its-task contract that
the sibling tests pin.

## Fix

Test-only, one test, `tests/test_gapfix_task_identities.py`
(`test_resume_mints_a_fresh_identity`, 27 insertions / 14
deletions in the file):

- The fake's second outcome goes from `("ok", {"done": True})`
  to `("block", event)` — the resumed worker blocks until the
  test releases it, exactly as `test_spawn_mints_task_identity`
  does for spawn. The body is wrapped in the same
  `try/finally: event.set(); manager.shutdown(wait=False)`
  shape that test uses, so a mid-test failure can never strand
  a blocked worker (the old test had no `finally`; the block
  waits at most 30 s, but the `finally` is the correct shape).
- A `status == "running"` pin is added between `resume()` and
  the `assertIsNotNone`: it nails the premise the old test only
  assumed — the run must still be live for "live while the task
  runs" to mean anything. If a future production change ever
  made `resume()` return a finished run again, this pin (not a
  confusing `None` from the store) names the breakage.
- Every original assertion is kept at the same strength:
  fresh id (`assertNotEqual`, `startswith("ident_")`),
  `assertIsNotNone(store.get(resumed.identity_id))` (line 147,
  untouched in wording), `completed` after `wait`, and
  `assertIsNone(store.get(resumed.identity_id))` after
  completion. A comment records why the instant-ok script could
  never observe the live identity.

## Before / after

### Target test

| | alone (before, 5×) | alone (after, 3×) |
|---|---|---|
| result | **fail** 5/5 — `assertIsNotNone … unexpectedly None` (`:147`) | **pass** 3/3 |

Negative control: with the mint suppressed
(`IdentityStore.create` patched to return `None`, probe
`neg_control.py`), the fixed test **fails** (1 failure, 0
errors) on the fresh-identity assertions (`AssertionError:
'' == ''` on the not-equal check — both ids empty when nothing
is minted). The test is live, not vacuous: it fails when resume
mints nothing, and passes when resume mints into the test's
store. There is no production change to revert for a
production-side negative control — production is untouched, and
the old test still fails on this same tree (the 5× before runs
above are on the current tree with only the test file changed).

### Touched file in full — `tests/test_gapfix_task_identities.py` (12 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 11 / 1 | **12 / 0** |

The 1 before-failure is S2. No neighbour identity test flips
in either direction — the neighbouring `SpawnIdentityTests`,
`BookingIdentityTests` and `PostingIdentityTests` all pass
before and after.

### Social organ tests (49 files, slice-165 definition)

| | slice 216 after (plain) | after plain #1 | after plain #2 | after isolated (retry) |
|---|---|---|---|---|
| collected | 1038 | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1031 / 5 / 1 (+1 error) | **1032 / 4 / 1 (+1 error)** | 1026 / 10 / 1 (+1 error) | 1026 / 10 / 1 (+1 error) |
| failure set | 5 + 1 error | **s216-after minus exactly S2** | plain #1 + 6 trendops flake failures (below) | **identical to plain #2** (modulo the extractor's header line) |

Plain #1: 1089 s (~18m09s), single attempt. Plain #2: 995 s
(~16m35s), single attempt. Isolated: see the restart note
below; the completed retry took 1174 s (~19m34s).

The primary after number is plain #1: **1032 passed / 4 failed /
1 skipped (+1 error)** — exactly the expected shape, and the
failure-set diff against slice 216's after-set is exactly the
one S2 line (plus the failset extractor's path/count header,
as in slice 216's own diff note).

### Service-restart note (isolated run)

The first isolated attempt was killed by a runtime restart
~8m44s in (partial log, ~20% progress, no junitxml). Per the
guard it was retried once from scratch (partial outputs
deleted first) and the retry completed cleanly; the retry is
the isolated run reported above. Both attempts are reported
here honestly; no partial run is reported as complete.

### Observed, not one of the slice's failures: the trendops render-QA flake (6 tests)

Plain #2 and the isolated run both carry 6 extra failures
absent from plain #1, all in the trendops real-render QA tests:

- `tests/test_trendops_museum.py::TestRenderManifest::test_manifest_carries_real_qa_verdict`
- `tests/test_trendops_museum.py::TestRenderManifest::test_stamp_sets_draft_id`
- `tests/test_trendops_museum.py::TestTrendopsExhibitor::test_render_becomes_artifact`
- `tests/test_trendops_museum.py::_RuntimeRig::test_apply_stamps_draft_onto_museum_card`
- `tests/test_trendops_watchvideo.py::TestWatchRealRender::test_real_cut_passes`
- `tests/test_trendops_watchvideo.py::_ChatRig::test_reply_carries_qa_pass`

All six assert `qa["status"] == "pass"` on a real ffmpeg render
of a testsrc clip cut at beats `[1.0, 2.0, 3.0]`
(`nomorals/media/director/watchvideo.py::_decide`, threshold
ratio 1.8). This is a pre-existing marginal-threshold flake,
**not** caused by this slice, proven three ways:

1. It fires in plain full-set runs too (plain #2) — it is not
   an isolated-HOME effect.
2. It reproduces alone-plain (6/6) and with
   `test_trendops.py` prepended (6/6), and in a standalone
   probe process (`probe_trendops.py`) that never imports the
   touched test file at all — 9/9 fail, so no code path this
   slice touched can be involved.
3. The mechanism is measured, not theorised: the probe prints
   the QA checks — the 1.0 s cut passes (ratio 2.28) and the
   3.0 s cut passes (2.09), but the 2.0 s cut measures ratio
   **1.42** against the 1.8 threshold (`max change 0.066 is
   only 1.42x the video's typical frame change (0.047)`), so
   `cuts` fails and `pacing` goes `unavailable`. The ratio is
   rock-stable at 1.42 across 6 standalone probes (1.41 under
   `taskset -c 0`), so in this cell's current state the 2.0 s
   cut sits just below the threshold; plain #1's pass was the
   lucky draw, not the norm. Ruled out as differentiators:
   the fps cap (`sample_fps_cap`, live env read, default 30,
   unset here), the ffmpeg binary (`/usr/bin/ffmpeg` 9.1 in
   every run), and CPU pinning.

It is outside this slice's scope (a different root cause from
S2 — a QA threshold vs a render that lands a cut just under
it), so it is recorded here, not fixed — the same treatment
slice 206 gave the presentation ticket-render timing flake. A
later slice owns it: the fix shape is either re-cutting the
test fixture so the 2.0 s spike clears the threshold with
margin, or the QA threshold itself — not a drive-by in S2.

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
| skip | `test_9_boomplay_search_live` | same |

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_gapfix_task_identities.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix re-scripts a fake
worker's outcome and adds assertions — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state is exactly its base state: it fails only
on the pre-existing drift — `tests/test_games_economy_branch.py:
11 direct clock reads, above baseline 9` — slice 212's note,
out of scope for this slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s217/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s217/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s217/tmp`.

- Exit code: **0**, single attempt, ~232 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (Devon runs on the scripted mock
  provider) and the native-libs-not-built INFO lines
  (pure-Python fallbacks).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock
  provider; native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–216. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s217/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 11 test files into the real home — the failure telemetry
`~/.nomorals/failures/museum.json` and ten generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 11 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s217/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars appeared in
the file diff this time.)

## Census

Regen was required: the fix adds net +6 non-blank,
non-comment lines to the test file, so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs`
(`'2,263,720 non-blank' not found`, README still pinned
2,263,714). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,714 → **2,263,720** (+6), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice217`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

S2 is now closed. The remaining social-organ failures, by slice
216's leftover table minus S2: **4 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| Singles | 2 | S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`) |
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

## Files changed

- `tests/test_gapfix_task_identities.py` — the S2 test's resumed
  worker blocks on an event instead of returning ok instantly;
  `status == "running"` pin added; `try/finally` added
  (27 insertions / 14 deletions).
- `README.md` — census re-pin, 3 spots (2,263,720 lines;
  branch slice217).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice217).
- `docs/CAPS_SWEEP_SLICE217.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s217/` —
  `probe_s2.py` + `probe_thread.py` (store/timeline diagnosis),
  `neg_control.py` (mint-suppressed negative control),
  `probe_trendops.py` (render-QA flake reproduction + ratio
  measurement), `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (social plain #1/#2 +
  isolated + neighbours + file before/after + stale + ratchet
  + trendops-alone `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs + `ruff_compare.txt`),
  `doctor.log` (exit 0, 14 ✓ / 8 ✗), `iso_home_after_iso/`
  + `iso_nmhome_after_iso/` + `iso_home_n9_after_plain/after_iso/`
  + `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 11 moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
