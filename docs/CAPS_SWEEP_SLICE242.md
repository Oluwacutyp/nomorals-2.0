# Caps sweep — slice 242: triage the 51 picklist-file failures, fix the deadthings ×16 store-dir drift (16/16)

## What this slice did

Triages all 51 pre-existing picklist-file failures on pristine base
and fixes the largest fixable cluster — the 16 failures in
`tests/test_deadthings_music_party.py` — all 16 green, the file fully
green (36/36), the 19-file picklist batch now 450:415/35/0 (was
450:399/51/0), failset diff exactly the 16 fixed. The cluster splits
into two test-side rig drifts with one root cause each, both proven
on pristine base before any edit:

- **×15: the verbs and the test read different group stores.**
  Since slice 16 (`b0407f88`, 2026-12-14), `_control_cgroup` roots
  its `GroupStore` in `context.settings.community_dir`
  (`<community_dir>/themed_groups`), but the test file's isolation
  fixture still patches `_DATA_DIR` to `tmp_path/"themed_groups"`
  while its `_ctx` sets `community_dir` to `tmp_path/"community"`.
  Every `_new_group` asserted "Group created" (the verb reported
  success) and then died on `GroupStore().list_groups()[0]` —
  `IndexError: list index out of range` — because the bare store
  read the empty patched dir while the verb had written to
  `tmp_path/"community"/"themed_groups"`. The fix points the
  fixture's `_DATA_DIR` at `tmp_path/"community"/"themed_groups"`,
  the same dir the verbs write to. No production code touched.
- **×1: the video-download fake's signature drifted from production.**
  `test_video_download_sends_the_file`'s fake `fetch_media` accepted
  only `(url, want, quality, context, swarm)`, but
  `download_service._run_fetch` now also passes `dest_dir` (plus
  `timeout`, `gif_*`, `format_spec`, `page_url`,
  `swarm_min_bytes`), so the job died with
  `_fetch() got an unexpected keyword argument 'dest_dir'` and no
  file was ever sent. The fix adds `dest_dir=None` explicitly and a
  `**_kw` catch-all for the rest of `_run_fetch`'s call. No
  production code touched.

No guard, cap, or policy line was weakened; no picklist floor
semantics touched (slices 237–239's floor at `picklist.py:825`
deliberately stands, and the ambiguous bare-title-repost /
cover-by-different-artist shapes remain a behaviour decision for
the owner); no test deleted; no assertion weakened — the 15 group
tests now exercise the same verbs against the same store they
always meant to, and the video test now exercises the same job path
against a fake whose signature matches the production call.

Worktree `~/workspace/nomorals-2.0-gc-s242`, base `d800280f`
(slice 241 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s242/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — the 51 on pristine base

Full 20-file picklist-exercising batch on pristine base
(`runs/picklist_before.txt` / `.xml`):
**450 collected, 399 passed / 51 failed / 0 skipped, 0 errors** —
the recorded 51, failset identical to slice 239's
(`picklist_other_before_failset.txt`), failure text identical apart
from tmp paths. Note on the count: the task brief says "19 files",
but slice 239's authoritative list
(`~/workspace/cap-sweep-scratch/s239/picklist_files.txt`, copied to
`s242/picklist_files.txt`) contains **20 files** (the delivery-contract
file is not among them) and collects exactly 450 — the "19" is a
miscount in the brief; the batch run here is the same 20-file,
450-test batch slice 239 ran.

Every cluster's representative was reproduced alone first (isolated
`HOME`/`NM_HOME` unless noted), and the fixed cluster was reproduced
alone per test (16/16, see below).

| # | Cluster (size) | Files / tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| A | **deadthings store-dir drift ×15** | `test_deadthings_music_party.py` ×15 (all `_new_group` users) | `IndexError: list index out of range` at `GroupStore().list_groups()[0]` (`test_deadthings_music_party.py:50`); the verb's "Group created" assertion passes first | Slice 16 rooted `_control_cgroup`'s store in `context.settings.community_dir`; the test fixture still patches `_DATA_DIR` to `tmp_path/"themed_groups"` while `_ctx` sets `community_dir` to `tmp_path/"community"` — verbs write to `community/themed_groups`, the test reads `themed_groups`. Rig gap (stale isolation patch), not a production bug: in production both default to `~/.devon/community/themed_groups` (`groups.py:63`) | **YES — fixed, 15/15** |
| A2 | **deadthings fake-signature drift ×1** | same file, `test_video_download_sends_the_file` | `AssertionError: no file was sent to the chat`; log: `_fetch() got an unexpected keyword argument 'dest_dir'` | The test's fake `fetch_media` predates `dest_dir` (and the other `_run_fetch` kwargs) in production's `download_service._run_fetch`. Rig gap, not a production bug | **YES — fixed, 1/1** |
| B | **shared-ledger `_silent()` pin ×11** | `test_media_picklist_failures.py` ×11 | `assert [Failure(ts=..., site='dj_live._wait_track', exc_type='Empty', ...), ...] == []` at every `_silent()` call | The tests pin that the picklist helpers record no failure, but `_silent()` asserts the SHARED real-home failure ledger is empty — and it is non-empty in this cell (recorded by earlier tests / real-home state). Reproduced alone plain 11/11 fail, alone isolated 11/11 pass (`runs/mpf_alone_plain.*` / `mpf_alone_iso.*`) | Fixable by isolating the ledger in the file (fixture), 11 — left for a later slice; this slice took the larger cluster |
| C | **download-scenarios delivery stall ×9** | `test_download_scenarios.py` ×9 (scenarios 1, 2, 3, 5, 6, 7, 8, 10, 11) | Mostly `assert False is True` (`job.result["sent"] is True`); scenario 3: `assert 'pick' in "couldn't download … (link failed recently (download_error))"`; scenario 10: failed-upload message shape | Probe-proven (`probe_ds1.py`, fresh isolated `NM_HOME`, single drive): the first download attempt records a `download_error` for the URL in the shared failure memory (`site=https://good.test/song.mp3, kind=download_error, source=url`), and the dead-link guard then refuses the candidate on the fallthrough's own retry ("link failed recently"). The rig's fakes (`ResumeDownloader._default_head/_default_get_range_stream` + the yt-dlp seam) no longer cover the path the engine actually takes — `PlaybackEngine.download` for `kind="url"` calls the tool-registry `media_download` (`playback.py:1015`), not the kit directly — so the first attempt fails against the sandbox and poisons the ledger for the retry. Rig gap + shared-ledger interaction; the exact first-attempt failure point is not yet pinned to a single line — needs a dedicated slice | NOT fixed here (needs its own root-cause probe; 9 < 16 anyway) |
| D | **preview-never-deliverable ×5** | `test_play_preview_never_deliverable.py` ×5 | Mixed: sweep order (`assert ['loadedhitz', …] == ['youtube']` — previews no longer swept out first); styled-header mismatch (expected plain `#x1F3B5 FEAR — NF…`, got decorated `Devon music engine` header); picklist-cleanliness (`assert 'Midnight Drive' in "I found “FEAR” … only as a 30-second preview…"`) | Production drift in the fallthrough/preview sweep + the styled-header pins (see cluster E): the tests pin an older fallthrough shape and the old plain header. Not root-caused to a single line yet | NOT fixed here |
| E | **styled-header pins ×4** | `test_play_download_background.py` ×3 + `test_play_pick_buttons.py` ×1 | `assert [('telegram', …)] == [('telegram', …)]` with the diff at the header: expected plain `Devon music engine`, got the fancy-font decorated header; `test_body_edits_plain_final_without_buttons`: expected plain `couldn't download …` text, got the decorated header prepended | Production now decorates play output with the fancy-font "Devon music engine" header; the tests pin the old plain header / plain final text. Stale pins vs deliberate styling | NOT fixed here |
| F | **surface-laws ×4** | `test_surface_laws.py` — ButtonHonesty ×2, PresentationFlow ×2 | ButtonHonesty: `'tap a tool below' unexpectedly found in …` (copy-rewrite no longer applied); `[[('🌐 Proxy', …)]] is not None` (numbered fallback not produced). PresentationFlow: `False is not true : telegram sent: […'⏳ looking for the track…']` — the flow stalls at the ack and never progresses | ButtonHonesty: production no longer rewrites the button-claim copy / no longer falls back to numbered lists on no-button platforms (drift, not root-caused to a line yet). PresentationFlow: the play flow never gets past the ack — plausibly the same delivery stall as cluster C, unproven | NOT fixed here |
| G | **living-chat-p2 ×2** | `test_living_chat_p2.py` — TestCardHost ×1, TestRenderForms ×1 | TestCardHost `test_supersede_platform_never_edits`: `Lists differ: [{'message_id': 'm1', …}] != []` — an edit landed where none was expected (reproduces alone in this cell). TestRenderForms `test_update_form_matches_platform_limit_evidence`: `'edit' != 'supersede'` | TestCardHost: the async fire-and-forget `CardStore.save` race slice 239 documented (reproduces alone here, not only in-batch). TestRenderForms: the update-form pin expects `supersede` where production now returns `edit` for the platform's limits — stale pin or production drift, not root-caused to a line yet | NOT fixed here |
| H | **flake (not a 51-member)** | `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send` | `back.message_id 'm1' != 'm2'` | The same async-save race as G's TestCardHost entry: `CardStore.save` (`living_cards.py:353-391`) writes fire-and-forget through the DB actor with a read-your-writes `_pending` overlay; the test asserts the durable row synchronously. Appeared once in after2 (36 failures), cleared on the after3 re-run (35) — the identical flake slice 239 saw in its first after batch | Left as-is (a synchronous-flush or retrying assertion in the test would be the fix) |

Cluster sizes: A+A2 = **16** (fixed), B = 11, C = 9, D = 5, E = 4, F = 4, G = 2. Total 51.

### Why the fix is test-side, not production-side

- **Cluster A:** the slice-16 rooting is deliberate and documented
  in `_control_cgroup` ("Rooted in the deployment's community dir
  when the context carries one … Without this, the league (which
  reads community_dir) and the verbs (which wrote the default)
  disagreed about home"). In production the two stores agree
  (default `_DATA_DIR` is `~/.devon/community/themed_groups`,
  i.e. `<default community_dir>/themed_groups`). Only the test's
  isolation patch disagreed, because it was written before slice 16
  (test file last changed `5fbfcce6`, slice 16 is `b0407f88`,
  2026-12-14; `5fbfcce6` is an ancestor of `b0407f88`). The
  probe (`probe_dt2.py`) proves the corrected patch makes the verb
  and the bare store agree, including the join verb. The other bare
  `GroupStore()` users in the file (backdating joins, emergency
  feeds, digest ticks, quiet gate) all read/write the same groups
  the verbs create, so they all want the same store — the full-file
  after-runs confirm no flip among the 20 previously-passing tests.
- **Cluster A2:** `_run_fetch`'s call is the production contract;
  the fake implements that contract and drifted from it. The fix
  tracks the contract (explicit `dest_dir`, `**_kw` for the rest),
  it does not change what the test asserts about delivery.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_dt.py`: `control_cgroup("new Testers …")` + bare `GroupStore()` with the OLD patch | "Group created" returned, `list_groups()` == `[]`, `_DATA_DIR/themed_groups` does not even exist — the group landed in `tmp/community/themed_groups/groups.json` |
| `probe_dt2.py`: same flow with `_DATA_DIR = tmp/"community"/"themed_groups"` | `list_groups()` == `[('grp_…', 'Testers')]`; join verb returns "Welcome to **Testers**! (2 members)" — the fix shape works |
| `probe_ds1.py` (cluster C): scenario 1 drive, fresh isolated `NM_HOME` | `job.result` = `sent: False`, text "link failed recently (download_error)"; the isolated ledger holds exactly one entry, `site=https://good.test/song.mp3, kind=download_error, source=url` — recorded during this single drive |
| `mpf` alone (cluster B) | plain 11/11 fail, isolated 11/11 pass — shared-ledger pin, not a picklist bug |
| alone reproductions (isolated) | `ds1`, `prev1`, `bg1`, `btn1`, `surf1`, `p2a`, `p2b` all exit 1 with the batch symptom — every cluster reproduces alone; none is batch-order-only |

## Fix

Test-only, `tests/test_deadthings_music_party.py`
(17 insertions / 3 deletions, 1 file). No production file touched.
No limit, cap, or behaviour changed. No test deleted.

- **`_isolated_home` fixture** (:20-36): `_DATA_DIR` now
  `tmp_path / "community" / "themed_groups"` with a comment naming
  slice 16 and the two dirs that disagreed. The isolation intent is
  unchanged (still under `tmp_path`, never the real home).
- **`test_video_download_sends_the_file` fake `_fetch`** (:294-308):
  signature gains `dest_dir=None` (explicit, the kw that broke it)
  and `**_kw` (the rest of `_run_fetch`'s call: `timeout`,
  `gif_seconds`, `gif_width`, `swarm_min_bytes`, `format_spec`,
  `page_url`), with a comment citing `download_service._run_fetch`.
  The canned `FetchMediaResult` is unchanged.

Not done: no production change, no `_DATA_DIR` default change, no
picklist-floor change, no change to the failure-ledger or the
dead-link guard, no change to `fetch_media` itself.

## Before / after

### Target tests (alone, isolated, 3 runs each)

All 16 fixed tests pass alone in all 3 after-runs (48/48, exit 0
every run; `runs/tgt1_r1..tgt16_r3.*`). Before, each failed alone
with the batch symptom (the 15 `_new_group` tests with the
`IndexError`, the video test with "no file was sent").

Negative control: the fixed file was copied to scratch, the base
blob restored over the worktree copy via
`git show d800280f:tests/test_deadthings_music_party.py` (no
stash), the file re-run — **all 16 fail again with the identical
failset** (`runs/dt_negctrl_failset.txt` diff vs
`runs/dt_before_failset.txt` empty apart from the header path)
**and identical failure text** (modulo object addresses). The
fixed file was then restored from the scratch copy; `git diff
--stat` back to exactly the fix (1 file, 17 insertions /
3 deletions) and `diff` of the restored file vs the saved copy
empty. The fixture path + the fake signature are what flip the
tests.

### Touched file in full

| File | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `tests/test_deadthings_music_party.py` (36 tests, none added/removed) | 20 / 16 / 0 | **36 / 0 / 0** | **36 / 0 / 0** | **36 / 0 / 0** |

The file is now fully green. The failset diff against before is
exactly the 16 fixed tests; no other flip.

### Picklist-exercising files in full (20 files)

| | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 399 / 51 / 0 | **415 / 35 / 0** | 414 / 36 / 0 (+1 flake, see note) | **415 / 35 / 0** |
| failure-set diff vs before | — | exactly the 16 fixed | + the H flake | **exactly the 16 fixed** |

**Flake investigated, not silently accepted:** the second after
batch showed one extra failure,
`test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
(`back.message_id` `'m1' != 'm2'`) — the identical one-off
slice 239 saw in its first after batch, same test, same async
`CardStore.save` race (cluster H). It is not a regression from
this slice — the test is in `test_living_chat_p2.py`, untouched,
and the mechanism is production's own fire-and-forget save. The
third after batch re-run (`runs/picklist_after3.*`) is **415 /
35 / 0 with the failset diff vs before exactly the 16 fixed** —
the test passes on re-run, so the flip is a one-off timing flake
in that async-save window, not a regression. It is left as-is for
a later slice.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the failset header path differs) |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1, matplotlib ×1, pass91 ×3 (pandas ×2, health-loop ×1 —
all env gaps, no installs). Note: the before run here used the
fixed tree, which is equivalent to base for this set — the touched
file is not in the commerce list and no production code changed.

### Social organ tests (49 files, slice-165 definition)

| | slice 241 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 241's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 241's isolated after set |

Plain run: ~17m44s (1064.914 s), single attempt, completed
cleanly. Isolated run: first attempt killed by a runtime restart
at ~18m22s, ~90% through, with no summary and no junitxml — a
partial run, never reported as complete; re-run from scratch
once per the guard, ~20m16s (1216.581 s), completed cleanly.
No test flips in either direction — expected: this slice touches
no production code and no social-set file.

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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: `http_403`) | same (`site_error` on the isolated run) |

Plain ~4m06s, isolated ~4m14s, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_deadthings_music_party.py` | 9 pre-existing (I001 ×6, F401 ×3) | **same 9, identical rule codes** (line numbers shift past the added lines; nothing new) |

No new ruff finding from this slice. The pre-existing findings
(unsorted import blocks, the unused `Path` / `mock` / `PickCache`
imports) are untouched — style debt, not this slice.

## Clock ratchet

No clock reads added or removed — the fix moves a fixture path,
extends a fake's signature, and adds comments — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after**.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s242/nm_home_doctor`, absolute paths; `HOME` also isolated to
`.../s242/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s242/tmp`.

- Exit code: **0**, single attempt, ~4m56s (295.754 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–241. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s242/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s242/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list. (A mid-work snapshot briefly
showed a new `~/.nomorals/failures/agents.partner.json` and two
transient SQLite sidecars `~/.nomorals/shared/claims.db-shm` /
`-wal` missing; by the final snapshot the partner file was gone
again and the sidecars were back — all runtime churn of the
suite's own stores, not files this slice left behind.)

Content note (one store file, verified as suite recordings): the
`media-download-failures.json` store total is 586 at the end of
this slice (slice 239 left it at 580) — the growth is the
suite's own recordings from the required plain runs (synthetic
`*.test` URLs from the picklist batch, the YouTube fixture URL,
archive.org, Boomplay `http_403` entries), left in place. No
probe pollution: every probe ran with isolated `NM_HOME`, and
the one recording the cluster-C probe made (the `good.test`
fixture URL) is verified sitting in the scratch isolated home
(`iso_nmhome_ds1/failures/media-download-failures.json`, total 1),
not the real home.

## Census

No regen was required: the fix adds only comment lines and reflows
one code line, so the counts are unchanged —
`tests/test_stale_numbers.py` **7/7** after (it was 7/7 at base
too). Direct measurement confirms: total lines **2,264,135**,
test functions **53,335**, test files 2,561, total files 5,868,
`nomorals/` lines 1,472,367, `nomorals/` files 3,280 — all identical
to slice 241's documented numbers. README.md and
`docs/SUITE_RUNTIME.md` were not re-pinned (nothing moved).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- **The remaining 35 picklist-file failures** (clusters B–G above):
  B ×11 (shared-ledger `_silent()` pin — the next-largest fixable
  cluster; isolate the ledger in the file), C ×9 (delivery stall;
  needs the first-attempt failure point pinned), D ×5, E ×4, F ×4,
  G ×2. The picklist floor's ambiguous shapes (bare-title reposts,
  covers by a different artist) remain a behaviour decision for the
  owner — untouched by this slice.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1 (chart-deterministic env
  gap — matplotlib missing, no installs), matplotlib ×1 (env gap),
  pass91 ×3 (pandas ×2 env gap, health-loop ×1 — slice 236 proved
  the health-loop test is the same pandas env gap). All five are
  env gaps in this cell.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- The one-off `test_failed_edit_falls_back_to_a_fresh_send` flake
  (async fire-and-forget `CardStore.save` race, cluster H) is left
  as-is; a synchronous-flush or retrying assertion in that test
  would be the fix, not anything in this slice's scope.

## Files changed

- `tests/test_deadthings_music_party.py` — fixture `_DATA_DIR`
  re-pointed under the context's `community_dir` + video fake
  signature tracking `_run_fetch` (17 insertions / 3 deletions).
- `docs/CAPS_SWEEP_SLICE242.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s242/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` (organ file list), `run_picklist.sh` /
  `run_commerce.sh` / `run_social.sh` / `run_n9.sh` (repeat
  runners), `runs/` (picklist before/after ×3 + dt before/after
  ×3 + negctrl + targets alone ×3 (tgt1..16_r1..r3) + alone
  reproductions (ds1, prev1, bg1, btn1, surf1, p2a, p2b, dt
  alone, dt video alone, mpf plain/iso alone) + commerce
  before/after + stale/ratchet after + social plain + isolated
  (first isolated attempt killed by a runtime restart at ~90%,
  partial txt kept as `social_after_iso_attempt1_partial.txt`) +
  neighbours plain + isolated `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`,
  `iso_home_*` / `iso_nmhome_*` (isolated homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_deadthings_music_party.py`
  (negative-control restore source),
  `probe_dt.py` / `probe_dt.txt` (old-patch verdict),
  `probe_dt2.py` (fixed-patch verdict),
  `probe_ds1.py` (cluster-C ledger verdict),
  `dt_targets.txt` (the 16 target node ids),
  `tmp/` (pytest TMPDIR).
