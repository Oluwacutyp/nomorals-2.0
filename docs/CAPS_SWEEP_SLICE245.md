# Caps sweep — slice 245: fix cluster D, the preview-never-deliverable ×5

## What this slice did

Fixes cluster D from slice 242's triage — the 5 failures in
`tests/test_play_preview_never_deliverable.py` — all 5 green, the file
fully green (17/17), the 20-file picklist batch now 450:439/11/0 in
all 3 after batches (was 450:434/16/0), the failset diff exactly the
5 fixed. No CardStore flake fired in any after batch this slice.

**Re-triage — cluster D was NOT one mechanism.** Slice 242's record
("fallthrough/preview-sweep drift + styled-header pins") describes
the visible symptoms correctly, but the cause is four layers, not
one — and two of the five failures have two layers each. The
re-triage is honest and probe-proven on pristine base before any
edit:

- **Layer 1 — shared-ledger condemnation (rig, blocks 3 tests in
  plain runs only).** The fallthrough consults the durable
  download-failure memory before attempting a candidate
  (`runtime_media.py` ~7870: `recorded_kind =
  dead_kind_for_url(cand_path)` → skip). The real-home ledger in
  this cell already records this file's very fixture URLs as
  `wrong_file` — the YouTube fixture URL
  (`https://www.youtube.com/watch?v=abcdefghijk`, newest entry
  ~3h old, `wrong_file` is persistent, TTL 6h) and the archive.org
  fixture URL — recorded by earlier suite runs. So alone-plain,
  `test_incident_preview_plus_full_delivers_full_only`,
  `test_fallthrough_clip_download_falls_through_to_real_track` and
  `test_fallthrough_clip_only_candidate_is_failure_not_sent` never
  reach `engine.download` at all (`call_count == 0`) and see a
  generic failure instead of the preview/clip behaviour they pin.
  Probe-proven (`probe_ledger.py`, fresh plain process):
  `dead_kind_for_url(YT) == 'wrong_file'`,
  `dead_kind_for_url(AR) == 'wrong_file'`; alone isolated, all
  three pass the download step. The same family as cluster B/C2
  (slices 243/244) — a rig isolation gap, not a production bug:
  the dead-link guard is doing exactly what it should for a
  genuinely failed link.
- **Layer 2 — styled-header pins (test pins, blocks incident +
  clip_download).** Once the ledger is isolated, both tests reach
  delivery — and then fail on the caption/line equality: production
  now delivers the designed music card
  (`render_music_caption`, owner correction 2026-11-30 — the card
  is design art in the message text, never an image) with the
  fancy-font "DEVON MUSIC ENGINE" header, while the tests pin the
  pre-card plain line (`_FEAR_LINE` = "🎵 FEAR — NF …"). This is
  D's own header pin, in this file — the same family as cluster
  E's pins in `test_play_download_background.py` /
  `test_play_pick_buttons.py`, but a different file and different
  assertions; E's 4 are left untouched.
- **Layer 3 — sweep mock coverage (rig, blocks the sweep test).**
  The test's mock list predates two sources that joined the sweep:
  `_loadedhitz_search_many` and `_audiomack_search_many`. Unmocked,
  they run live in the sandbox and return real hits (probe P1:
  kinds `['loadedhitz', 'loadedhitz', 'audiomack', 'audiomack',
  'audiomack', 'youtube']`), so the sweep no longer returns just
  `['youtube']`. The test's own comment names this failure mode
  ("an unmocked source runs live, and Mdundo did").
- **Layer 4 — picklist-floor test data (test data, blocks
  preview_match).** The old namesake "Midnight Drive" / "Someone
  Else" predates the picklist floor (owner report 2026-12-06,
  slices 237–239): it shares no title token with "FEAR" and names
  a contradicting artist, so `pick_list_eligible` is False
  (`match_confidence` 0.0) and the fallthrough returns the
  previews-only honest-absence line instead of a pick-list. The
  floor is deliberate and untouched; the test data is stale
  (same shape as slice 244's s3 data fix). Probe P4: "FEAR
  Midnight Drive Mix" / "" scores confidence 0.4 (below the 0.5
  confident floor, yet pick-eligible) and produces the offer
  with the namesake in the list and the preview truth in the
  collapsed detail.

No guard, cap, or policy line was weakened: the dead-link guard
still refuses genuinely failed links (its kinds and TTL are
untouched; only the tests' homes are isolated); the picklist
floor is untouched (`picklist.py:825` contradicting-artist floor
is deliberate owner-reported protection; bare-title-repost /
cover-by-different-artist shapes remain an owner behaviour
decision). No test deleted; no assertion weakened except the two
pins that asserted a shape production deliberately no longer
produces (the pre-card line, the pre-floor namesake) — both
re-pinned to the current contract, not loosened.

Worktree `~/workspace/nomorals-2.0-gc-s245`, base `e4ad81de`
(slice 244 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s245/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Triage — cluster D on pristine base

The shape **differs** from slice 242's record in mechanism, not in
symptom, so this slice re-triaged: the record's "fallthrough/preview
sweep drift + styled-header pins" is exactly what shows — but the
sweep failure is unmocked sources running live, the fallthrough
failures are the shared ledger condemning the fixture URLs before
any download, the header failures are the designed card, and the
picklist failure is floor-stale test data. The picklist batch on
pristine base is 450:434/16/0 (the negative-control batch below)
with a failset identical to slice 244's after (16) — i.e. this
slice's base already contains slices 242–244, and the 5 cluster-D
tests are the only `test_play_preview_never_deliverable` members
of the 16.

| # | Cluster (size) | Tests | Exact symptom (base) | Root cause | Fixable here? |
|---|---|---|---|---|---|
| D1 | **shared-ledger condemnation ×3** | `test_play_preview_never_deliverable.py` incident, clip_download, clip_only (plain only) | `engine.download.call_count == 0`; clip_only: `assert 'clip, not the full' in "couldn't download “FEAR” from any source."` | real-home ledger holds the fixture URLs as `wrong_file` (persistent, 6h TTL); `dead_kind_for_url` skips the candidates before any download | **YES — fixed (rig fixture)** |
| D2 | **styled-header pins ×2** | incident, clip_download (isolated too) | `assert '✦•┈๑⋅⋯ ⋯⋅๑┈•...peacethefirst' == '#x1F3B5 FEAR — NF\n...y FEAR reverb'` — caption/line is the designed card | production delivers `render_music_caption` (owner correction 2026-11-30); tests pin the pre-card plain line | **YES — fixed (test pin)** |
| D3 | **sweep mock coverage ×1** | `test_sweep_excludes_previews_keeps_full_and_attempts` | `assert ['loadedhitz', …] == ['youtube']` | `_loadedhitz_search_many` + `_audiomack_search_many` joined the sweep after the test; unmocked they run live | **YES — fixed (rig mocks)** |
| D4 | **floor-stale namesake ×1** | `test_fallthrough_preview_match_plus_namesake_picklist_is_clean` | `assert 'Midnight Drive' in "I found “FEAR” by NF — but only as a 30-second preview. No source has the full track, so there's nothing to send."` | namesake shares no title token + contradicting artist → floor keeps it off the list | **YES — fixed (test data)** |

### Why the fix is test-side, not production-side

- **Layer 1 is rig, not production.** The dead-link guard is
  correct behaviour for a genuinely failed link; only the tests
  re-use fixture URLs that the shared ledger already condemns.
  The per-test isolated `NM_HOME` + `clear_failures()` fixture is
  the same seam slices 243/244 installed in the neighbouring
  files; the store resolves `NM_HOME` per call, so redirecting it
  per test + clearing is enough. Nothing about the guard changes.
- **Layer 2 is a pin, not production.** The designed card is the
  current contract (owner correction 2026-11-30); the tests pin
  the pre-card line. Re-pinning `_FEAR_LINE` to the literal card
  keeps the tests pinning the exact delivered copy.
- **Layer 3 is rig, not production.** The sweep's source list is
  production's contract; the test's mock list implements that
  contract and drifted from it. The fix tracks the contract
  (two more mocks), it does not change what the test asserts
  about the sweep.
- **Layer 4 is test data, not the floor.** The floor is deliberate
  owner protection; the namesake predates it. Renaming the
  namesake to a floor-passing but non-confident variant ("FEAR
  Midnight Drive Mix", artist "", confidence 0.4) preserves the
  law the test pins — preview partitioned out, genuine full-track
  candidate listed — against the current floor.
- **Deliberately NOT done:** no change to the dead-link guard
  (kinds, TTL, `if kind in dead_kinds` skip), no picklist-floor
  change, no change to `render_music_caption` or the card design,
  no change to `search_candidates_detailed`'s source list, no
  test deleted.

### Probe verdicts (pristine base)

| Probe | Verdict |
|---|---|
| `probe_d.py p1` — sweep kinds with the test's mock list | `['loadedhitz', 'loadedhitz', 'audiomack', 'audiomack', 'audiomack', 'youtube']`; attempts show `loadedhitz-search — ok (2)`, `audiomack-search — ok (8)` — the two unmocked sources run live |
| `probe_d.py p2` — incident caption (isolated) | Download happens (`call_count` 1, youtube candidate); caption is the designed card (fancy-font header + script song/artist + version hint + lyrics/save lines + "Powered by peacethefirst" footer) — the `_FEAR_LINE` literal in the fix is this exact string |
| `probe_d.py p3` — clip-download `out` (isolated) | Downloads 2, sent True; `out` is the same designed card — same header pin as incident |
| `probe_d.py p4` — floor math + offer | "Midnight Drive"/"Someone Else": conf 0.0, pick False. "FEAR Midnight Drive Mix"/"": conf 0.4, confident False, pick True; the offer carries "30-second preview" in the collapsed detail, the styled namesake row, no "30s preview", no preview URL, no `[iTunes]` row |
| `probe_d.py p5` — clip-only (isolated) | Download 1, sent False; report carries "the file that came down is only 30s long — a preview-length clip, not the full 213s track" — the `read_metadata` mock still drives the verdict via `DownloadOrchestrator.verify` → `accept_artifact` → `_accept_song` (the library's full-track verdict), so the mocks are live, not dead |
| `probe_ledger.py fresh` — `dead_kind_for_url` at process start, real home | YT URL: `wrong_file`; archive.org URL: `wrong_file` — the condemnation is in the persisted ledger, not in-process |
| `probe_ledger.py after_clear` — scenarios-style fixture cycle (NM_HOME→tmp, clear, clear, back) | Back on the real home: YT `wrong_file` again — a single fixture cycle does NOT un-condemn; the reload path works as documented |
| alone reproductions (plain) | all 5 fail alone plain with the batch symptom |
| alone reproductions (isolated) | sweep, incident, preview_match fail isolated (header / floor / sweep — ledger-independent); clip_download fails isolated on the header only; clip_only PASSES isolated — the ledger layer proven by mode alone |

## Fix

One file (`tests/test_play_preview_never_deliverable.py`,
129 changed lines). No production file touched. No limit, cap,
or behaviour changed. No test deleted.

- **Autouse `_isolated_download_failure_home` fixture (rig).**
  Per-test isolated `NM_HOME` + `clear_failures()`, copied from
  slice 244's scenarios seam, with a comment naming the fixture
  URLs the real-home ledger condemns. Fixes the plain-only layer
  of incident, clip_download and clip_only.
- **`_FEAR_LINE` re-pinned to the designed card (test pin).**
  The literal `render_music_caption` output for FEAR/NF
  (fancy-font header, script song/artist, version hint, lyrics
  line, save/similar/preview line, "Powered by peacethefirst"
  footer), with a comment citing the owner correction
  2026-11-30. Fixes incident's caption assertion and
  clip_download's `out == _FEAR_LINE`.
- **Sweep mocks: `_loadedhitz_search_many` +
  `_audiomack_search_many` returning `[]` (rig).** The 21-source
  mock list is now driven through `contextlib.ExitStack`
  (loop-entered patches) instead of one long `with` chain — see
  below.
- **preview_match namesake (test data + assertion).** `other`
  becomes "FEAR Midnight Drive Mix", artist `""` (confidence
  0.4 — below the 0.5 confident floor, yet pick-eligible), with
  a comment naming the floor and the old namesake's failure.
  The "Midnight Drive" assertion becomes the styled picklist
  rendering (`"ℳ𝒾𝒹𝓃𝒾ℊ𝒽𝓉 𝒟𝓇𝒾𝓋ℯ" in out`) — the picklist rows
  wear the design system's script names, so the plain substring
  never appears in the output; the assertion still pins that the
  namesake is in the list.

### The CPython `with` limit (found in-slice, worth recording)

Adding the two mocks to the single `with` chain (19 → 21 items)
broke collection: `SyntaxError: too many statically nested
blocks` at the `with` line. A minimal repro pins it: a 19-item
`with` compiles on CPython 3.12.3, a 21-item one does not — and
splitting into two nested `with`s (11 + 10) fails too, at the
inner `with`: the limit counts total nesting depth in the
function (~20 blocks), not items per statement. The fix is
`ExitStack` with loop-entered patches — one block, same explicit
21-source list. The base file's 19-item chain was one item under
the limit; any future source added to the sweep would have
tripped it the same way.

One cosmetic fix in-slice: the first `_FEAR_LINE` comment
rendered the 🎵 emoji as the literal text `#x1F3B5` (an
encoding slip in the edit); the comment now says so in plain
ASCII. The constant itself was never affected (the equality
assertions prove it byte-for-byte).

## Before / after

### Target tests (alone, 3 runs each, plain and isolated)

All 5 fixed tests pass alone in all 3 after-runs in both modes
(30/30; `runs/tgt_after_plain_r1..3_*` /
`runs/tgt_after_iso_r1..3_*`). Before, each failed alone plain
with the batch symptom; sweep, incident and preview_match also
failed alone isolated.

| | before plain | before isolated | after plain (×3) | after isolated (×3) |
|---|---|---|---|---|
| per-target alone | 0 / 5 | 1 / 5 (clip_only only) | **5 / 5, 5 / 5, 5 / 5** | **5 / 5, 5 / 5, 5 / 5** |
| full file (17 tests) | 12 / 17 (5 fail) | 13 / 17 (4 fail) | **17 / 17 (exit 0)** plain | **17 / 17 (exit 0)** isolated |

Negative control: the fixed file was copied to scratch
(`negctrl_fixed_test_play_preview_never_deliverable.py`), the
base blob restored over the worktree copy via
`git show e4ad81de:tests/test_play_preview_never_deliverable.py`
(no stash), and the file re-run — **all 5 fail again with the
identical failset** (`runs/prev_negctrl.*`, failset diff vs
`runs/prev_before.*` empty) **and identical failure texts**
(modulo tmp paths). The full picklist batch was also re-run on
the base blob — **450:434/16/0, all 5 D tests fail again**
(`runs/picklist_picklist_negctrl.*`). The fixed file was then
restored from the scratch copy; `diff` of the restored file vs
its saved copy empty and `git diff --stat` back to exactly the
fix (1 file; the ExitStack rework grew it to 129 changed lines
from the first 65-line version — same fix, restructured mock
list). The fixture + header pin + sweep mocks + namesake data
are what flip the tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_play_preview_never_deliverable.py` (17 tests, none added/removed) | 12 / 17 plain, 13 / 17 isolated | **17 / 17 (exit 0)** plain + isolated (re-run once more after the comment-only fix, still 17/17) |

### Picklist-exercising files in full (20 files)

| | before (negctrl batch) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| collected | 450 | 450 | 450 | 450 |
| passed / failed / skipped | 434 / 16 / 0 | **439 / 11 / 0** | **439 / 11 / 0** | **439 / 11 / 0** |
| failure-set diff vs before | — | exactly the 5 fixed | same | same |

The three after failsets are identical to each other. The 11
remaining failures are E ×4, F ×4, G ×2, plus the known
time-of-day flake (see below). The CardStore.save flake
(cluster H) fired in **none** of the after batches this slice
(and not in the negctrl batch either).

**The first before-batch was contaminated, not a baseline —
read this before trusting any 13-failure number.** The first
`picklist_before` run (450:437/13/0) showed only 2 D failures:
incident, clip_download and clip_only *passed* in-batch on the
old code. That run started while this slice's edits were
landing mid-run (the file's mtime is 00:39:08, the batch
started 00:38): pytest imported the test module *between* the
fixture+header edit and the sweep-mock/namesake edits — so the
batch ran a half-fixed module (fixture + styled `_FEAR_LINE`
in, old sweep mocks + old namesake still there). That explains
it exactly: the 3 ledger/header tests passed (the fixture and
the correct header literal were already in), sweep and
preview_match failed with the old symptoms. The bisection
runs that followed (scenarios+preview, picklist+preview,
first-half+preview, second-half+preview — all on the base blob,
all 5 failing) rule out a batch-order ledger effect, and the
full-batch negative-control re-run reproduces all 5 failing.
The 13-failure run is therefore **not** the before baseline;
the negctrl batch (450:434/16/0) is. Its partial output is kept
as `runs/picklist_picklist_before.*` with the contamination
noted here, not silently re-labelled.

**The after1 first attempt was killed by a runtime restart**
at ~80% through, with no summary and no junitxml — a partial
run, never reported as complete (kept as
`runs/picklist_after1_attempt1_partial.txt`); re-run from
scratch once per the guard, ~5.7 min, completed cleanly.

**The digest time-of-day flake (not one of the 51).**
`tests.test_deadthings_music_party::test_digest_tick_publishes_busy_group_and_watermarks`
fails in the negctrl batch and in all 3 after batches. It is the
pre-existing flake slice 244 documented: the test pins `now` to
noon today while the tick requires ≥5 posts in the last 6h
before `now` (`groups.py:1786-1788`, `window_s = 6 * 3600`);
the posts are timestamped at the real clock. These batches ran
in the evening MST (posts after noon, outside the window), so
it fails at this hour and passes in the morning. It is in the
before failset too, so the before→after diff is unaffected.
No file in this slice touches it.

### Commerce organ tests (14 files, slice 194/195 list + guard)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the failset header path differs) |

The 5 remaining failures are the triage leftovers, unchanged:
camel ×1 (`test_chart_deterministic`), matplotlib ×1
(`test_matplotlib_rung_registers_stocked_font`), pass91 ×3
(`test_health_loop_probes_keyless_with_real_fetches_only`,
`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale` — all env gaps, no
installs). Note: the before run here used the fixed tree, which
is equivalent to base for this set — the touched file is not in
the commerce list and no production code changed.

### Social organ tests (49 files, slice-165 definition)

| | slice 244 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 244's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 244's isolated after set |

Plain run: ~17m14s (1034.155 s), isolated run: ~19m38s
(1177.936 s), single attempt each, both completed cleanly. No
test flips in either direction — expected: no touched file is
in the social 49 and no production code changed. The 2 failures
are the same G ×2 `cryptography`-missing pair:
`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
`test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.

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

Plain ~3m13s, isolated ~3m07s, single attempt each, both
completed cleanly. No live-test flake on either run this slice.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the worktree,
`~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_play_preview_never_deliverable.py` | All checks passed | **All checks passed** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix adds a fixture,
re-pins a header literal, extends a mock list, and changes test
data — so `tests/test_no_direct_clock.py` needs no re-pin and
was not re-pinned. Its state: **2/2 at base and after** (run
together with `test_stale_numbers.py`: 9/9, exit 0 after the
census re-pin; before the re-pin the stale
`test_test_and_line_counts_in_docs` failed exactly as expected,
8/9, which is the signal the counts moved).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`.../s245/nm_home_doctor`, absolute paths; `HOME` also isolated
to `.../s245/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s245/tmp`.

- Exit code: **0**, single attempt, ~3m50s (229.548 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–244. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s245/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,702 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s245/realhome_leaked/`. Final
file-list diff vs the before snapshot: only the two transient
SQLite sidecars `~/.nomorals/shared/claims.db-shm` /
`claims.db-wal` (live-DB WAL files, normal churn — the same
pair slice 242 saw appear and disappear mid-work), left in
place. No probe pollution: every probe ran with isolated
`NM_HOME`, and the ledger reads the probes made are verified
sitting in the scratch isolated homes, not the real home.

Content note: the real-home media ledger
(`~/.nomorals/failures/media-download-failures.json`, total 599,
552 entries) is untouched by this slice — no writes to it
during the work (mtime 2026-12-22 00:16, before this slice's
runs). The `wrong_file` entries condemning the fixture URLs
were recorded by earlier suite runs, not by this slice.

## Census

Regen was required: the fix adds 23 non-blank, non-comment
lines, so total lines moved 2,264,182 → **2,264,205**
(`nomorals/` 1,472,370 unchanged). Regen via
`~/workspace/cap-sweep-scratch/s142/regen_census.py`; README 3
spots + `docs/SUITE_RUNTIME.md` re-pinned in the same commit, no
`.py` file added/removed between regen and commit.
`tests/test_stale_numbers.py` **7/7** after (with
`test_no_direct_clock.py` 2/2, 9/9 total, exit 0). Direct
measurement: total lines **2,264,205**, test functions **53,335**
(unchanged), test files 2,561 (unchanged), total files 5,868
(unchanged), `nomorals/` lines 1,472,370, `nomorals/` files 3,280
(unchanged).

## Leftovers

- **The remaining 10 picklist-file failures** (clusters E–G from
  slice 242's triage, plus the digest flake): E ×4
  (styled-header pins — `test_play_download_background.py` ×3 +
  `test_play_pick_buttons.py` ×1; the same re-pin shape this
  slice applied to D's two header pins, in their own files), F
  ×4 (surface-laws — ButtonHonesty ×2 + PresentationFlow ×2),
  G ×2 (living-chat-p2 — TestCardHost supersede-never-edits +
  TestRenderForms update-form pin). Cluster E is the
  next-largest fixable cluster. The picklist floor's ambiguous
  shapes (bare-title reposts, covers by a different artist)
  remain a behaviour decision for the owner — untouched by this
  slice.
- **The demonstrator header pin**
  (`test_play_progress_demonstrator.py::test_song_journey_shows_measured_stages_and_honest_retry`,
  final assertion only): cluster E styled-header drift, same
  family as this slice's D2 pins. Left deliberately; fixing it
  belongs with cluster E.
- **The CardStore.save flake** (cluster H):
  `test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
  — fired in none of this slice's batches (3 after + 1 negctrl
  + 1 contaminated before), so no new evidence either way. A
  synchronous-flush or retrying assertion in that test would be
  the fix; not this slice's scope.
- **The deadthings digest clock-flake**
  (`test_deadthings_music_party.py::test_digest_tick_publishes_busy_group_and_watermarks`):
  fails when a plain run lands in the evening local time
  (noon-today pin vs the 6h recency window). Pre-existing, not
  one of the 51, not this slice's scope.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1, matplotlib ×1, pass91 ×3
  (all env gaps in this cell).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell. (No installs — do not install `cryptography`.)

## Files changed

- `tests/test_play_preview_never_deliverable.py` — autouse
  `_isolated_download_failure_home` fixture (per-test isolated
  `NM_HOME` + `clear_failures()`) + `_FEAR_LINE` re-pinned to
  the designed music card + sweep mocks for LoadedHitz/Audiomack
  via `ExitStack` + preview-match namesake ("FEAR Midnight Drive
  Mix", artist `""`) + styled picklist-row assertion (129
  changed lines).
- `README.md` — census re-pin (total lines 2,264,182 →
  2,264,205; measured branch slice244 → slice245), 3 spots.
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers +
  branch), 2 spots.
- `docs/CAPS_SWEEP_SLICE245.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s245/` —
  `failset.py` / `failtext.py` (junitxml extractors),
  `picklist_files.txt` / `social_files.txt` (organ file lists),
  `run_picklist.sh` / `run_commerce.sh` / `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (picklist before
  (contaminated) + negctrl batch + after ×3 (after1 attempt 1
  killed by a runtime restart, partial kept, re-run from
  scratch) + prev before/after plain+iso + negctrl file + targets
  alone plain/iso ×3 (`tgt_after_plain/iso_r1..3`) + bisect
  runs (picklist+preview, scenarios+preview, first-half+preview,
  second-half+preview, all on the base blob) + commerce
  before/after + stale/clock before/after + social plain +
  isolated + neighbours plain + isolated `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log`, `iso_home_*` / `iso_nmhome_*`
  (isolated homes), `nm_home_doctor/` + `doctor_home/`
  (isolated doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_added.txt` / `realhome_removed.txt` +
  `realhome_leaked/` (the 6 moved files),
  `negctrl_fixed_test_play_preview_never_deliverable.py`
  (negative-control restore source),
  `probe_d.py` / `probe_p1..p5.txt` (pristine-base probes),
  `probe_ledger.py` / `probe_ledger_fresh.txt` /
  `probe_ledger_afterclear*.txt` (ledger verdicts),
  `d_targets.txt` (the 5 target node ids), `base_prev.py`
  (base blob for the compile check), `tmp/` (pytest TMPDIR).
