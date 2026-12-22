# Caps sweep — slice 244: fix cluster C, the download-scenarios delivery stall ×9

## What this slice did

Fixes cluster C from slice 242's triage — the 9 failures in
`tests/test_download_scenarios.py` — all 9 green, the file fully
green (15/15), the 20-file picklist batch now 450:434/16/0 in all 3
after batches (was 450:426/24/0), the failset diff exactly the 9
fixed **plus** the known one-off CardStore.save flake
(`test_failed_edit_falls_back_to_a_fresh_send`, cluster H) firing
in all 3 after batches. The expected 450:435/15/0 is missed by
exactly that one flake, which passes alone 3/3 on this tree and
is absent from both base-tree batches — see the picklist section.

**Re-triage — cluster C was NOT one mechanism.** Slice 242's record
("first attempt records a `download_error` for the URL in the shared
failure memory, dead-link guard refuses the fallthrough's own retry")
describes the visible symptom correctly, and the first-attempt
failure point is now pinned to a line — but the cause is three
layers, not one, plus two test-side pins. The re-triage is honest
and probe-proven on pristine base before any edit:

- **Layer 1 — capability gate (rig, blocks all 9).**
  `PlaybackEngine.download` (`nomorals/media/playback.py:1022`)
  calls tool-registry `media_download` with the default actor
  `"system"` and no capabilities. `ToolRegistry._call_inner`
  (`nomorals/tools/registry.py` ~4463, denial at ~4633) runs in
  default grant mode `"context"`: the grant is
  `context.capabilities` if a CapabilitySet is present, else
  `CapabilitySet.none()`. The shared rig `_context` in
  `tests/test_play_progress_demonstrator.py:130-141` built a bare
  `SimpleNamespace(settings, db, tools, extras)` with **no
  capabilities**, so every download was denied before any fake
  engaged: `"actor 'system' lacks 'net.download'"`. The engine
  returns `ok=False`, and the fallthrough
  (`nomorals/media/runtime_media.py:8109`) records
  `record_url_failure(url, "download_error", source="url")` — the
  record slice 242 saw. The download never reached
  `MediaDownloader.download`; the kit fakes and the yt-dlp seam
  fake never engaged. In production the owner context carries
  `CapabilitySet.all()` (registry comment: "the owner context
  Devon runs under carries CapabilitySet.all()"), so the rig was
  under-privileged relative to production, not production
  under-capable.
- **Layer 2 — missing ledger-isolation fixture (rig, blocks s7 +
  s11 in-file).** `test_play_progress_demonstrator.py` has an
  autouse `_isolated_download_failure_home` fixture (per-test
  `NM_HOME` + `clear_failures()`), but autouse fixtures do not
  travel with imports — `test_download_scenarios.py` lacked it.
  s3 records `down.test` as dead, so s7 skips it (source_index
  max 1≠2); s6 records `html.test` as `wrong_file`, so s11 skips
  it. Cross-scenario contamination inside one file, through the
  shared ledger.
- **Layer 3 — mixed-cause free-text misclassification
  (production, s5 + the demonstrator's `fail.test`).** The
  fallthrough classifies failure from the engine's free-text
  reason via `download_failures.classify_failure`
  (`nomorals/media/download_failures.py:128`). The tool's
  `MediaError` text includes a stage summary, e.g.
  `"mixed failures across stages: site_error, no_media_found"`
  (`zero.test`) or `"site_error, network_failure"`
  (`fail.test`). The old text order checked `site_error` before
  `no_media` and did not match the underscore form
  `no_media_found`, so it classified `site_error` ∈
  `SOURCE_DEAD_KINDS` and condemned the whole kind `"url"` for
  the song (`runtime_media.py` ~7906: `if kind in dead_kinds`
  skip) — the good next candidate was skipped. The downloader's
  own memory (`_mem_kind`, `downloader.py` ~2095-2112) already
  ranks `NO_MEDIA` above `SITE_ERROR` and had recorded
  `zero.test` as `no_media`; the fallthrough's text
  classification disagreed with the downloader.
- **s3 — pick floor (test data, not the floor).** alt1
  "Other One"/X and alt2 "Other Two"/Y share no title token with
  query "Song" → `match_confidence` 0.0 → `pick_list_eligible`
  False (`picklist.py:825`) → `pick_items` empty → no offer →
  no "pick" in the text. Production is correct; the test data
  predates the floor.
- **s11 — stale chat pin (test assertion).** Delivery succeeded;
  only `texts[-1].startswith("🎵")` failed. The success path
  **deletes** the ack (`runtime_media.py` ~4005-4010: "a SUCCESS
  removes the ack (the file message IS the card)"), so the last
  ack edit is the "⬆️ Uploading 100%" progress render; the
  caption is the designed card
  (`music_card.render_music_caption`), which never starts with
  🎵.

No guard, cap, or policy line was weakened: the dead-link guard
still refuses genuinely failed links on a fresh attempt within
TTL (its kinds and TTL are untouched; only the fallthrough's
text-to-kind mapping was re-ordered so a mixed-cause failure is
read the way the downloader itself reads it). No picklist floor
semantics touched (`picklist.py:825` contradicting-artist floor
is deliberate owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain an owner behaviour
decision). No test deleted; no assertion weakened except the s11
pin, which asserted a shape the success path deliberately never
produces (see Fix).

Worktree `~/workspace/nomorals-2.0-gc-s244`, base `7828129f`
(slice 243 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s244/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — cluster C on pristine base

The shape **differs** from slice 242's record in mechanism, not in
symptom, so this slice re-triaged: the record's "first attempt
records `download_error`, guard refuses the retry" is exactly what
happens — but the first attempt fails at the capability gate
(registry denial, before any downloader code runs), and two
further layers (ledger isolation, text classification) each block
a subset. The picklist batch on pristine base is 450:426/24/0
with a failset identical to slice 243's after (24) — i.e. this
slice's base already contains slices 242–243, and the 9 cluster-C
tests are the only `test_download_scenarios` members of the 24.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| C1 | **capability gate ×9** | `test_download_scenarios.py` s1,2,3,5,6,7,8,10,11 | every scenario fails to deliver; s3 text: `couldn't download "song" from any source… (link failed recently (download_error))` | rig `_context` carries no capabilities → registry denies `media_download` (`actor 'system' lacks 'net.download'`) → fallthrough records `download_error` for the URL | **YES — fixed (rig grant)** |
| C2 | **ledger isolation ×2 in-file** | s7, s11 (also hit via s3/s6 recordings) | s7 skips `down.test` (source_index max 1≠2); s11 skips `html.test` | no per-test `NM_HOME` fixture in the scenarios file; earlier scenarios' ledger entries poison later ones | **YES — fixed (rig fixture)** |
| C3 | **mixed-cause misclassification ×1 (+1 demonstrator)** | s5 (`zero.test`); demonstrator `fail.test` | `zero.test` classified `site_error` → whole kind `url` condemned → good next candidate skipped | `classify_failure` checked `site_error` before `no_media`, missed `no_media_found`, had no `network_failure` mapping | **YES — fixed (production reorder)** |
| C3a | **pick floor, test data** | s3 | `pick_items` empty, no "pick" in text | alt titles share no token with "Song" → confidence 0.0 → floor | **YES — fixed (test data only)** |
| C3b | **stale chat pin** | s11 | delivery ok, `texts[-1].startswith("🎵")` false | success deletes the ack; caption is the designed card, never 🎵-prefixed | **YES — fixed (test assertion)** |

### Why the fix is rig + production, on the correct side each

- **Layer 1 is rig, not production.** The registry's default
  grant mode is the documented contract ("context" mode: the
  caller's context supplies capabilities; the owner context
  carries `CapabilitySet.all()`). Production callers pass a real
  owner context; only the test rig built a capability-less
  context. Granting the rig `CapabilitySet.all()` matches what
  production does — it does not widen any production grant.
- **Layer 2 is rig, not production.** The ledger is shared and
  persistent by design; the scenarios file simply never isolated
  it per test, while the file it imports its rig from already had
  the exact fixture. Copying that fixture (not changing ledger
  semantics) is the cause-level fix.
- **Layer 3 is production, not rig.** The downloader already
  classifies the same mixed failure as `no_media` (its `_mem_kind`
  ranking); the fallthrough's text classifier was the only reader
  that disagreed, and it is the reader that decides whether the
  next candidate is tried. Re-ordering its checks so `no_media`
  outranks `site_error` — and mapping `network_failure` to
  `download_error` (a transport break is not source hostility;
  the taxonomy deliberately leaves `network_failure` out of
  `SOURCE_DEAD_KINDS`) — aligns the fallthrough with the
  downloader. The guard itself (kinds, TTL, `if kind in
  dead_kinds` skip) is untouched.
- **Deliberately NOT done (reasoned through, do not revisit):**
  structured-kind plumbing from tool → engine → fallthrough
  (`svc.failure` is `site_error` for `zero.test` per the
  `kinds_to_failure` order BOT>NETWORK>SITE>NO_MEDIA, and
  `site_error` for `down.test`, which s3/s7 rely on the text
  classifier reading as `download_error` — plumbing the
  structured kind would break s3/s7); changing the fake message
  "yt-dlp seam down" to a dependency-shaped one (the browser
  stage's real GET to the fake hosts yields `site_error` in the
  sandbox SSL error, so `site_error` remains in the mixed text
  anyway).

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_c1.py` — capability denial | Pinned: `PlaybackEngine.download` → `media_download` denied `"actor 'system' lacks 'net.download'"` (registry ~4633); record stack from `runtime_media.py:8109`, kind `download_error`, source `url` |
| `probe_c2.py` — grant | Grant fixes s1, s2, s6, s7, s8 and s11-delivery; cross-scenario ledger contamination noted (s3→s7, s6→s11) |
| `probe_c3.py` — s3 / s5 / s11 | s3: confidence 0.0, pick-eligible False. s5: ENGINE called only for `zero.test`, `FETCHED=['zero.test']`; ledger `[no_media source='' (downloader), site_error source='url' (fallthrough)]` — the two readers disagree. s11: ack deleted, edits end at "Uploading" |
| `probe_c4.py` — per-stage kinds | `zero.test`: direct `site_error` / kit `no_media_found` / proxy none / browser `site_error` (real GET, sandbox SSL error). Demonstrator rig kit = `network_failure` per its log `"mixed failures across stages: site_error, network_failure"`. (`fail.test` row used the wrong fake — `_fake_head` has no `fail.test` → KeyError; that row is ignored) |

## Fix

Three files (81 insertions / 9 deletions). One production file,
two rig files.

- **`nomorals/media/download_failures.py` — `classify_failure`
  reorder + `network_failure` mapping (production).** New check
  order, with comments citing slice 244: local → timeout → 403 →
  404 → 5xx → **no_media** (now matched on the underscore form
  `"no_media"` in addition to `"no downloadable"` / `"no
  media"`, and checked **before** site-error) → **network_failure
  → `"download_error"`** (new; a transport break is not source
  hostility) → site_error → download_error. Callers:
  runtime-media fallthrough (string reasons — the fixed path),
  `sources.py` (exception objects, `_classify_exception` path,
  unaffected), downloader as `_classify_download_failure` for
  `likely_cause` text. No test file pins the text order (verified
  by grep; `test_downloader.py` tests a *different* function,
  `downloader.classify_failure`).
- **`tests/test_play_progress_demonstrator.py` — capability grant
  (rig, 13 lines).** `_context` now passes
  `capabilities=CapabilitySet.all()` (with comment). This is the
  shared rig imported by `test_download_scenarios.py`,
  `test_download_orchestration.py`, and `test_cover_video.py`.
- **`tests/test_download_scenarios.py` — ledger fixture + s3
  data + s11 assertion (rig/test, 51 lines).**
  - Autouse `_isolated_download_failure_home` fixture, copied
    from the demonstrator file (per-test `NM_HOME` +
    `clear_failures()`; `import pytest` placed before the
    `from tests...` import for ruff I001).
  - s3 alt data: alt1 title `"Song of the Other One Live"`
    artist `""`, alt2 `"Song of the Other Two Live"` artist `""`
    (confidence 0.4 — not confident, `F1 < 0.5 =
    MATCH_SCORE_FLOOR`, but pick-eligible; equal confidence →
    stable order [alt1, alt2]). Note the stopword trap avoided:
    "of"/"the" are stripped, so `"Song of the Other One"` =
    {song,other,one} → F1 0.5 = the floor → confident (DANGER).
    `_collect(chat.key, title="Song of the Other Two Live")`
    updated (was "Other Two") since the pick-job label is the
    picked title. The floor itself is untouched.
  - s11 assertion: now asserts `job.result["ack_id"] in
    rt.gateway.deletes` and `rt.gateway.files[0][3].startswith(
    render_music_text_card("Song","A"))` (import inside the test).
    Journal + stream assertions unchanged (already passing).

Not done: no guard/kind/TTL change, no picklist-floor change, no
ledger-semantics change, no structured-kind plumbing (see above),
no test deleted.

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 9 fixed scenarios pass alone in all 3 after-runs in both
modes (54/54; `runs/tgt_after_plain_r1..3_*` /
`runs/tgt_after_iso_r1..3_*`). Before, each failed alone plain
with the batch symptom.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 9 | 0 / 9 (gate blocks both modes) | **9 / 9, 9 / 9, 9 / 9** | **9 / 9, 9 / 9, 9 / 9** |
| full file (15 tests) | 6 / 15 (9 fail) | 6 / 15 | **15 / 15 (exit 0)** plain once + in batch ×3 | **15 / 15 (exit 0)** ×3 (`ds_after2/3/4_iso`) |

Negative control: the three fixed files were copied to scratch
(`negctrl_fixed_*`), the base blobs restored over the worktree
copies via `git show 7828129f:<file>` (no stash), and the
picklist batch re-run — **450:425/25/0, all 9 scenarios fail
again with identical failure texts** (modulo tmp paths,
including s3's `(link failed recently (download_error))`), and
the demonstrator file re-run — **1/3** (song_journey +
whatsapp fail, exactly the before state). The fixed files were
then restored from the scratch copies; `diff` of each restored
file vs its saved copy empty and `git diff --stat` back to
exactly the fix (3 files, 81 insertions / 9 deletions). The
25th batch failure in the negative-control run is a pre-existing
time-of-day flake, not a regression: see the picklist section.

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_download_scenarios.py` (15 tests) | 6 / 15 plain, 6 / 15 isolated | **15 / 15 (exit 0)** plain + isolated ×3 |
| `tests/test_play_progress_demonstrator.py` (3 tests) | 1 / 3 plain, 1 / 3 isolated (song_journey + whatsapp fail) | **2 / 3** plain + isolated — whatsapp fixed; song_journey still fails on its final assertion `assert "Devon music engine 💥" in caption` (caption uses the fancy-font header `"💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"`) — **cluster E styled-header drift, deliberately left as a documented leftover** (out of this slice's scope; the file is in no counted set) |
| `nomorals/media/download_failures.py` (no dedicated test file) | — | covered by the picklist batch, the neighbours set (`test_fix17_weaknesses` imports it) and the adjacent-file runs below |

Adjacent files the shared rig touches, full after isolated, all
exit 0: `test_download_orchestration.py` (`orch_after_iso`),
`test_cover_video.py` (`cover_after_iso`),
`test_gapfix_mdundo_demoted.py` (`mdundo_after_iso`),
`test_downloader.py` (`downloader_after_iso`).

### Picklist-exercising files in full (20 files)

| | before | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 426 / 24 / 0 | **434 / 16 / 0** | **434 / 16 / 0** | **434 / 16 / 0** |
| failure-set diff vs before | — | exactly the 9 fixed, **plus** the CardStore flake (see below) | same | same |

Batch times: before 358s, after1 608s, after2 520s, after3
321s (after1/2 ran under concurrent pytest load in the cell).
The three after failsets are identical to each other.

**The CardStore.save flake (cluster H, known one-off).**
`tests.test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
(`AssertionError: 'm1' != 'm2'`) appears in **all 3 after
batches, absent in both base-tree batches** (before and the
negative-control re-run). Alone on the fixed tree it **passes
3/3** (`p2_alone_after_r1..3`, each exit 1 only on the expected
G leftover `test_supersede_platform_never_edits`). It is the
pre-existing async fire-and-forget `CardStore.save` race
documented by slices 239/242: the test asserts the durable row
synchronously while the save races through the DB actor. No
causal path from this slice's change to it — the test does not
import the touched rig, does not call `classify_failure`, and
does not use the new fixture; the only link is batch timing
(the batch now does real download work before
`test_living_chat_p2` runs). Its in-batch frequency (3/3 after
vs 0/2 before) is reported as observed, not explained away.
Fixing the race itself (synchronous flush / retrying assertion)
is cluster G/H work, out of this slice's scope. Expected
450:435/15/0 is therefore 450:434/16/0 in practice until that
race is fixed.

**The 25th failure in the negative-control batch.**
`tests.test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
failed in the negative-control batch only (450:425/25/0) and
fails **alone on the base tree too**. It is a pre-existing
time-of-day flake in the test, unrelated to this slice: the test
pins `now` to noon today (`datetime.now().replace(hour=12, …)`)
while the tick requires ≥5 posts in the last 6h before `now`
(`groups.py:1786-1788`, `window_s = 6 * 3600`); the posts are
timestamped at the real clock. The batch ran 00:05–00:14 UTC,
so the posts were ~12h before noon — outside the window —
while every earlier batch ran after 06:00 UTC, when the posts
land inside it. It passes again after 06:00 UTC. No file in
this slice touches it; it is recorded here so the negctrl
25 ≠ 24 is not misread as a regression.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain, slice 243's after on this exact base tree) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs). No separate commerce before-run was made this slice:
the base tree (`7828129f`) **is** slice 243's head, so slice
243's after numbers are the before baseline for this tree, and
the after failset matches them exactly.

### Social organ tests (49 files, slice-165 definition)

| | slice 243 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 243's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 243's isolated after set |

Plain run: ~18m26s (1105.5s), isolated run: ~22m (1319.6s),
single attempt each, both completed cleanly. No test flips in
either direction — expected: no touched file is in the social
49 (verified by grep; the only shared production file,
`download_failures.py`, is not exercised by any social-set
file). The 2 failures are the same G ×2 `cryptography`-missing
pair: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before plain | before isolated | after plain | after isolated |
|---|---|---|---|---|
| collected | 250 | 250 | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | 249 / 0 / 1 | **249 / 0 / 1 — identical** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` | same | same | same |

Before numbers are slice 243's after on this exact base tree
(`7828129f` = slice 243 head); after matches them in both
modes. No live-test flake on any run this slice.

## Ruff on the touched files

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `nomorals/media/download_failures.py` | All checks passed | **All checks passed** |
| `tests/test_download_scenarios.py` | All checks passed | **All checks passed** |
| `tests/test_play_progress_demonstrator.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice. One finding was caught and
fixed in-slice: the first placement of `import pytest` above the
`from tests...` import tripped I001 (unsorted import block);
moving it before the import clears it — the same pattern as
slice 243.

## Clock ratchet

No clock reads added or removed — the fix grants capabilities,
adds a fixture, re-orders text checks, changes test data, and
updates one assertion — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (run together with `test_stale_numbers.py`: 9/9,
exit 0 after the census re-pin; before the re-pin the stale
`test_test_and_line_counts_in_docs` failed exactly as expected,
6/7, which is the signal the counts moved).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s244/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s244/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s244/tmp`.

- Exit code: **0**, single attempt, ~4m07s (246.7s), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–243. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s244/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout. (One
trap was hit and discarded early in the slice: a junitxml landed
under the isolated home because `~` tilde-expanded to the
isolated `HOME` — absolute paths were used in isolated runs
after that.)

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,704 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` (1 entry, a manifest
JSONDecodeError recorded during a run) and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`
(`test_profiles.py` writes them via `nm_path` to the real home).
Per the slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s244/realhome_leaked/`. Final
file-list diff vs the before snapshot: only the two transient
SQLite sidecars `~/.nomorals/shared/claims.db-shm` /
`claims.db-wal` (live-DB WAL files present at snapshot time,
checkpointed away since — normal churn, not test files). The
real-home media ledger itself (`~/.nomorals/failures/media.json`)
is untouched by this slice (mtime 2026-12-19 06:24) — the new
fixture's teardown clears went to the isolated homes, never the
real home.

## Census

Regen was required: the fix adds 18 non-blank, non-comment lines
(most added lines are comments, which the counter does not count),
so total lines moved 2,264,164 → **2,264,182** (`nomorals/`
1,472,367 → 1,472,370). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,182**, test functions **53,335**
(unchanged), test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,370, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The remaining 15 picklist-file failures** (clusters D–G from
  slice 242's triage): D ×5 (preview-never-deliverable —
  `test_play_preview_never_deliverable.py` ×5), E ×4
  (styled-header pins — `test_play_download_background.py` ×3 +
  `test_play_pick_buttons.py` ×1), F ×4 (surface-laws —
  `test_surface_laws.py` ButtonHonesty ×2 + PresentationFlow ×2),
  G ×2 (living-chat-p2 — TestCardHost
  supersede-never-edits + TestRenderForms update-form pin).
  Cluster D is the next-largest fixable cluster. **Negative
  result worth recording:** slice 242 hypothesised the F
  PresentationFlow stall was "plausibly the same delivery stall
  as cluster C" — it is not (or not only): both PresentationFlow
  tests still fail after this slice's fix unblocks delivery
  everywhere else, so their stall has a different (or
  additional) cause, unproven.
- **The demonstrator header pin** (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only — every earlier assertion in the test now
  passes): cluster E styled-header drift, same family as the E ×4
  above. Left deliberately; fixing it belongs with cluster E.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — fired in all 3 after batches this slice, passes alone 3/3,
  absent from both base-tree batches. A synchronous-flush or
  retrying assertion in that test would be the fix; not this
  slice's scope.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails only when a plain run lands between 00:00–06:00 UTC
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)
- The picklist floor's ambiguous shapes (bare-title reposts,
  covers by a different artist) remain a behaviour decision for
  the owner — untouched by this slice.

## Files changed

- `nomorals/media/download_failures.py` — `classify_failure`
  reorder (no_media before site-error, underscore form matched)
  + `network_failure` → `"download_error"` mapping
  (26 changed lines).
- `tests/test_download_scenarios.py` — autouse
  `_isolated_download_failure_home` fixture (per-test isolated
  `NM_HOME` + `clear_failures()`) + s3 alt titles
  (`"Song of the Other One/Two Live"`, artist `""`) +
  `_collect` title update + s11 assertion (ack deleted, caption
  is the designed card) + `import pytest` (51 changed lines).
- `tests/test_play_progress_demonstrator.py` —
  `capabilities=CapabilitySet.all()` on the shared rig `_context`
  (13 changed lines).
- `README.md` — census re-pin (total lines 2,264,164 →
  2,264,182; `nomorals/` 1,472,367 → 1,472,370; measured branch
  slice243 → slice244), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE244.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s244/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` / `run_targets.sh` (repeat runners), `runs/`
  (picklist before + after ×3 + negctrl batch + targets alone
  plain/iso ×3 (`tgt_after_plain/iso_r1..3`) + scenarios +
  demonstrator full plain/iso (`ds_after_plain`,
  `ds_after2/3/4_iso`, `demo_after_plain`, `demo_after2_iso`,
  `demo_negctrl`) + adjacent-file iso runs (`orch_after_iso`,
  `cover_after_iso`, `mdundo_after_iso`,
  `downloader_after_iso`) + `p2_alone_after_r1..3` +
  `dt_alone_negctrl` + commerce after + stale/clock before/after
  + social plain + isolated + neighbours plain + isolated
  `.txt/.xml`, `*_failset.txt` files), `probe_c1..c4.py`
  (pristine-base probes), `doctor.log`, `iso_home_*` /
  `iso_nmhome_*` (isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_after2.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_download_scenarios.py` /
  `negctrl_fixed_test_play_progress_demonstrator.py` /
  `negctrl_fixed_download_failures.py` (negative-control restore
  sources), `tmp/` (pytest TMPDIR).
