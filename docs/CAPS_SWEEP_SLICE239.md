# Caps sweep — slice 239: re-pin the picklist relevance floor (P1 ×2) — the floor was right, the tests were stale

## What this slice did

Closes the last cluster in `tests/test_play_delivery_contract.py` —
the P1 picklist relevance floor ×2 (slice 237's triage): the
owner-report 2026-12-06 floor (`nomorals/media/picklist.py:825`)
excludes the namesake "Ya Man Ain't Me" by Cover Crew from the pick
list, so `test_blocked_match_namesake_not_sent_picklist_offered`
and `test_picklist_choice_delivers_the_chosen_candidate` pin
pre-floor behaviour. The diagnosis, probe-proven on pristine base,
is that **the floor is correct for these inputs and the tests are
stale pins** — the namesake is a different song by a contradicting
artist, not a same-song repost or cover — so this slice re-pins the
tests to the true floored contract at the same strength, with a new
negative control proving the pin discriminates the floor's verdict
from a dead pick-list path. No production code is touched. The file
is now fully green (21/21). No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s239`, base `7a7d9059`
(slice 238 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s239/tmp`. All probes
ran with isolated `HOME`/`NM_HOME`; plain runs used the real home
(leaks moved, not deleted — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

File in full on pristine base (`runs/file_before.txt` / `.xml`):
**20 collected, 18 passed / 2 failed / 0** — the recorded P1 ×2.
Both reproduced alone first. Exact failures:

| Test | Exact error (base) |
|---|---|
| `test_blocked_match_namesake_not_sent_picklist_offered` | `assert "Ya Man Ain't Me" in out` — `out` is `couldn't download “Lifestyle (YA MAN)” from any source.\n1 match blocked.\n<blockquote expandable>⚠ found “Lifestyle (YA MAN)” — Ayo Maff on SoundCloud — but couldn't download it (This video is DRM protected).</blockquote>` — no pick list at all |
| `test_picklist_choice_delivers_the_chosen_candidate` | `token = re.search(r"pick:([0-9a-f]{8})", out).group(1)` — `AttributeError: 'NoneType' object has no attribute 'group'` — no `pick:` token to extract |

## Diagnosis — the floor, its history, and the probe verdicts

### What the floor is

`pick_list_eligible` (`nomorals/media/picklist.py:825`, added
2026-12-08 in commit `e6a9545e` for the owner report 2026-12-06:
"fast Ava by Amy" offered Famy, Add Me Up, a contradicting artist
and freesound chrome as picks) has three gates, all fail-closed:
not a junk page/site title; shares at least one requested title
token (`match_confidence` above zero); and the artist field, when
it names an artist, does not contradict the requested artist
(`artists_contradict`). It is wired into the delivery-contract
partition in `runtime_media.py:7791` — a non-confident candidate
reaches `pick_items` only through it — so when it returns False
for every alternative, `if gated and pick_items:` is False and the
fall-through returns the plain honest blocked report
(`runtime_media.py:8139` onward), with no list and no token.

The user rule it protects (MEMORY.md music section): "a repost by
someone other than the artist still counts if it shows it is the
same song." The floor implements that rule, not contradicts it:
it rejects only when the artist field names a DIFFERENT artist
and the title carries no trace of the requested artist or song —
the shape "shows it is the same song" does not cover.

### Chronology: the tests were stale at birth

The two P1 tests, the floor, and its wiring into
`_play_send_with_fallthrough` all landed in the SAME commit,
`e6a9545e` (2026-12-08): `git log -S` for the test names, for
`pick_list_eligible`, and for the `pick_items` wiring all point
at that one commit, and its version of the test file already
carries the `assert "Ya Man Ain't Me" in out` / `pick:`-token
assertions beside the floored production. The tests pin the
2026-10-20 delivery contract ("offer the namesake as a CHOICE,
not sent as the delivery") while the same commit's floor
deliberately supersedes exactly that offer for a contradicting
artist. They never passed against the floored production.

### Probe verdicts (pristine base, `probe_floor.py`)

Query "Lifestyle (YA MAN)" by Ayo Maff unless noted:

| # | Candidate (title, artist) | `pick_list_eligible` | `match_confidence` | `artists_contradict` | `title_names_artist` | `title_claims_cover` | `is_confident_match` |
|---|---|---|---|---|---|---|---|
| 1 | exact test inputs: "Ya Man Ain't Me", "Cover Crew" | **False** | 0.571 | True | False | False | False |
| 2 | true repost, artist matches: "Lifestyle (YA MAN)", "Ayo Maff" | **True** | 1.0 | False | False | False | True |
| 3 | true repost, artist in title, fan uploader: "Ayo Maff - Lifestyle (YA MAN)", "FanUploader" | False | 0.75 | True | True | False | **True** |
| 4 | true repost, bare title, fan uploader: "Lifestyle (YA MAN)", "FanUploader" | False | 1.0 | True | False | False | False |
| 5 | cover by a different artist: "Lifestyle (YA MAN) (cover)", "Cover Crew" | False | 0.857 | True | False | True | False |
| 6 | cover, artist in title, different artist: "Ayo Maff - Lifestyle (YA MAN) (cover)", "Cover Crew" | False | 0.667 | True | True | True | False |
| 7 | genuinely different track: "Dealer", "Some Dealer" | False | 0.0 | True | False | False | False |
| 8 | same title, different artist: "Lifestyle (YA MAN)", "DJ Kaywise" | False | 1.0 | True | False | False | False |

Ava owner-report controls (query "Ava" by "Amy") all hold:
Famy / Amy Root / Add Me Up / BigX rows → False; real Ava →
True. (`test_play_ava_amy.py` alone: 22/22 at base.)

Reading the probe:

- **#1 (the test inputs) is unambiguously a correct rejection.**
  The namesake shares only the parenthetical tokens (confidence
  0.571) — its head word "Lifestyle" is absent, it does not name
  Ayo Maff, and it carries no cover token. The file's own
  docstring calls it "a namesake that merely shares the
  parenthetical", and `test_matcher_namesake_is_not_confident`
  pins that it is not the requested song. It is a genuinely
  different song by a genuinely contradicting artist. Under EVERY
  narrowing of the floor the probe supports — the
  `is_confident_match` escape (title names the requested artist),
  a head-word/recall title-match escape, a cover-token escape —
  #1 still fails all three escapes, so no production narrowing
  would make these tests pass. The tests pin a superseded
  contract: **stale pin**.
- **#2 shows the floor does NOT block a true repost** when the
  artist field names the artist — it is eligible (and confident,
  so auto-sent). The repost rule survives the floor for
  correctly-attributed reposts.
- **#3 is moot for the pick list**: `is_confident_match` is True
  (the `title_names_artist` escape), so the delivery path
  auto-sends it and the pick-list `elif` never runs.
- **#4 and #5/#6 are the genuinely ambiguous shapes**, recorded
  honestly, NOT fixed here (see Leftovers): a bare-title repost
  by a fan uploader (exact title, confidence 1.0) and a cover by
  a different artist are both hidden from the owner entirely —
  not sent, not listed — while `title_claims_cover`'s docstring
  calls covers "pick-list material". But the ambiguity is real:
  a bare title plus a contradicting artist field cannot
  distinguish a repost from a different artist's same-titled
  song or a cover, and the floor's documented design is to fail
  closed on exactly that ambiguity ("Three gates, all cheap,
  all fail-closed"); the codebase's own settled notion of "title
  evidence" is `title_names_artist` (used by
  `is_confident_match`), which #4/#5 fail. Admitting covers
  would need a mini-matcher (a bare cover-token escape would
  admit a namesake-shaped cover too — "Ya Man Ain't Me (cover)"
  clears gate 2 at F1 0.5), i.e. a behaviour decision for a
  later slice or the owner, not a unilateral weakening of an
  owner-reported rule in this slice. No production change was
  forced to make tests pass, and no user-rule protection was
  silently weakened.

### Sibling check

`pick_list_eligible` has one production caller
(`runtime_media.py:7791`) and is exercised by 20 test files
(this file + 19 others — see Picklist-exercising files below).
The same floor affects no other test in this file: the other
"no pick list" assertions (`test_found_but_blocked_everywhere_names_every_block`,
`test_e2e_blocked_exact_match_no_substitution`) pin the
floor-consistent outcomes and pass. The 19 other files were run
in full before → after (below); their failure set is unchanged
apart from one investigated flake (see below).

## Fix

Test-only, `tests/test_play_delivery_contract.py`
(102 insertions / 10 deletions, 1 file). No production file
touched. No limit, cap, or behaviour changed. No test deleted.

- **New `REUP` fixture** (:136-141): the ELIGIBLE alternative
  the floored contract offers — "Lifestyle (YA MAN) [reup]" by
  `""` (empty artist field, the title-evidence fallback):
  `pick_list_eligible` True, `is_confident_match` False (artist
  coverage 0 < 0.5), so it is pick-list material, never
  auto-sent. The namesake stays excluded beside it.
- **New `_BLOCKED_NO_PICK_LINE`** (:143-148): the honest blocked
  report, pinned byte-exact from the live run (generated by
  `apply_fix.py` from `probe_repin.txt`, never typed from
  memory). Any list appended to it, or any change to the blocked
  line, fails the pin.
- **New `_REUP_PICK_ROW`** (:150-153): the styled pick-list row
  the re-upload renders as, pinned byte-exact from the live run
  (`probe_repin2.txt`).
- **`test_blocked_match_namesake_not_sent_picklist_offered`**
  (:237-271): the two stale assertions replaced at the same
  strength — `"Ya Man Ain't Me" not in out`,
  `re.search(r"pick:[0-9a-f]{8}", out) is None`, and
  `out == _BLOCKED_NO_PICK_LINE` — with the earlier
  blocked-report assertions (`sent is False`, one download of
  the SoundCloud match, `send_file` never called, "SoundCloud" /
  "DRM" / "couldn't download" in out, `"sent “" not in out`)
  unchanged. The test's name is historical (it now pins that NO
  pick list is offered for the namesake); it is kept unchanged so
  the before/after and negative-control chain stays exact, and a
  comment in the test says so.
- **New negative control
  `test_picklist_floor_excludes_namesake_not_the_list`**
  (:274-311): the re-pin is not vacuous — it is the FLOOR, not a
  dead pick-list path, that keeps the namesake out. It pins the
  unit verdicts for the exact inputs
  (`pick_list_eligible("Ya Man Ain't Me", "Cover Crew", …) is
  False`, `pick_list_eligible("Lifestyle (YA MAN) [reup]", "",
  …) is True`) and runs the same rig twice: namesake only → the
  exact blocked report, no list, no token; re-upload only → a
  list is offered with a token and the styled row. If the floor
  were weakened to admit the namesake, the first half fails; if
  pick lists stopped working entirely, the second half fails.
  (The second rig clears the durable failure memory first — the
  per-test fixture does the same at setup — otherwise the first
  rig's DRM failure makes the match skip as "link failed
  recently" instead of being attempted; caught in the probe,
  `probe_repin.txt` vs `probe_repin2.txt`.)
- **`test_picklist_choice_delivers_the_chosen_candidate`**
  (:475-511): the round-trip survives with the offered pick
  changed. The first half now offers `[NAMESAKE, REUP]`: one
  download (the SoundCloud match, DRM-blocked), the list offered
  for the re-upload with the namesake absent from it
  (`"pick one" in out`, `"Ya Man Ain't Me" not in out`,
  `_REUP_PICK_ROW in out`, token extracted). The owner then picks
  the offered re-upload ON PURPOSE (`pick {token} 1`); the job
  downloads `/tmp/reup.mp3` (stem "reup", a single informative
  word — absence of evidence, so the identity verdict passes it
  as unverified, the slice-238 mechanism) and sends it;
  `send_file` called once, the re-upload's title in the job
  result. The test's purpose — the owner's choice IS delivered —
  is unchanged; only the choice is one the floor actually
  offers.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_blocked_match_namesake_not_sent_picklist_offered` | **0 / 1** (`assert "Ya Man Ain't Me" in out`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_picklist_choice_delivers_the_chosen_candidate` | **0 / 1** (`AttributeError: 'NoneType'...group`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new negative control `test_picklist_floor_excludes_namesake_not_the_list` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

(Three after-runs, all 3/3.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show 7a7d9059:tests/test_play_delivery_contract.py` (no
stash), the original targets re-run — **both fail again with
the identical symptom** (`assert "Ya Man Ain't Me" in out` at
:237, `AttributeError: 'NoneType' object has no attribute
'group'` at :402). The fixed file was then restored from the
scratch copy; `git diff --stat` back to exactly the fix (1 file,
102 insertions / 10 deletions). The re-pin is what flips the
tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_play_delivery_contract.py` (20 → 21 tests, +1 negative control) | 18 / 2 / 0 | **21 / 0 / 0** |

The file is now fully green. The failset diff against before is
exactly the 2 fixed tests plus the new control.

### Picklist-exercising files in full (20 files)

Every test file importing `nomorals.media.picklist` (19 others
besides the touched file), run as one batch before → after:

| | before | after run 1 | after run 2 |
|---|---|---|---|
| collected | 450 | 450 | 450 |
| passed / failed / skipped | 399 / 51 / 0 | 398 / 52 / 0 | **399 / 51 / 0** |
| failure-set diff vs before | — | +1 (see flake note) | **empty** |

The 51 before-failures are pre-existing base failures in this
cell, unchanged by this slice (no production code touched, and
the touched file is not in this batch): `test_deadthings_music_party`
×16, `test_media_picklist_failures` ×11, `test_download_scenarios`
×9, `test_play_preview_never_deliverable` ×5,
`test_play_download_background` ×3, `test_surface_laws` ×4
(ButtonHonesty ×2, PresentationFlow ×2), `test_living_chat_p2`
×2 (TestCardHost ×1, TestRenderForms ×1), `test_play_pick_buttons`
×1. Spot-check of the cause: `test_media_picklist_failures`
fails all 11 alone on base too, on its `_silent()` pin
(`mf.recent_failures() == []`) — the shared real-home failure
ledger is non-empty in this cell; the same file passes 11/11
with isolated `NM_HOME` (`runs/picklist_failures_iso.txt`).
`test_play_ava_amy.py` alone: 22/22 at base.

**Flake investigated, not silently accepted:** the first after
batch showed one extra failure,
`test_living_chat_p2.TestCardHost::test_failed_edit_falls_back_to_a_fresh_send`
(`back.message_id` `'m1' != 'm2'`). It is not a regression from
this slice — the batch does not contain the touched file, no
production code changed, and the test passes alone (just run:
`runs/p2_alone_after.txt`, 2 pre-existing failures only, this
test passing). The mechanism is in production's own design:
`CardStore.save` (`living_cards.py:353-391`) writes
fire-and-forget through the DB actor ("a synchronous write here
made every game move burn the full write-lock timeout (30s)"),
with a read-your-writes `_pending` overlay; the test asserts
the durable row synchronously after a revise whose fallback
send re-saves the card. The identical after batch re-run
(`runs/picklist_other_after2.*`) is **399 / 51 / 0 with the
failset diff vs before EMPTY** — the test passes on re-run, so
the flip is a one-off timing flake in that async-save window,
not a regression. It is left as-is for a later slice (a
synchronous-flush or retrying assertion in the test would be
the fix, not anything in this slice's scope).

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the failset header path differs) |

The before run reproduces slice 238's after-set exactly
(298:293/5/0, failset identical). The 5 remaining failures
are the triage leftovers, unchanged: camel ×1, matplotlib
×1, pass91 ×3 (pandas ×2, health-loop ×1 — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 238 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 238's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 238's isolated after set |

Plain run: ~16m42s (1002.168 s), single attempt, completed
cleanly. Isolated run: first attempt killed by a runtime restart
at ~18m16s, ~90% through, with no summary and no junitxml — a
partial run, never reported as complete; re-run from scratch
once per the guard, ~16m46s (1006.232 s), completed cleanly.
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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the
worktree, `~/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `tests/test_play_delivery_contract.py` | 1 pre-existing I001 (import block unsorted: the multi-line `picklist` import, lines 31-32) | **same 1 pre-existing I001 — no new finding** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pin changes string
assertions and the new control calls
`_play_send_with_fallthrough` directly — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (slice 229
closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s239/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s239/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s239/tmp`.

- Exit code: **0**, single attempt, ~3m59s (239.299 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–238. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s239/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain
runs. The plain pytest runs leaked 6 test files into the real
home — the usual failure telemetry
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s239/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list.

Content note (one store file, verified clean): the
`media-download-failures.json` store went 571 → 580 (+9) from
the required plain runs — five synthetic `*.test` URLs from the
picklist batch, one YouTube fixture URL
(`https://www.youtube.com/watch?v=abcdefghijk`, ts
1797867746.63008, wrong_file) recorded by
`test_play_preview_never_deliverable.py` (which defines the same
`YT_URL` and has no NM_HOME-isolating fixture), one archive.org
fixture URL, and two Boomplay `http_403` entries from the
neighbours live tests. Those are the suite's own recordings
from required plain runs, left in place. No probe pollution:
every probe ran with isolated `NM_HOME`, and the one recording
my probe rig made (the SoundCloud fixture URL, ts
1797867353.6524909) is verified sitting in the scratch isolated
home (`iso_nmhome_probe/failures/media-download-failures.json`,
total 1), not the real home.

## Census

Regen was required: the fix adds a net +42 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check
on `test_test_and_line_counts_in_docs` (expected `53,335 test
functions`, docs still said `53,334`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,087 → **2,264,129** (+42), test
functions 53,334 → **53,335** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,367, `nomorals/` files
3,280 — all unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice239`, same date 2026-12-21) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- **The floor's ambiguous shapes (observed, not fixed):**
  bare-title reposts by a fan uploader (probe #4: exact title,
  confidence 1.0, still excluded) and covers by a different
  artist (probe #5/#6: `title_claims_cover` True, still
  excluded) are hidden from the owner entirely — not sent, not
  listed — while `title_claims_cover`'s docstring calls covers
  "pick-list material". Whether the floor should admit them
  (e.g. the `is_confident_match` title-names-artist escape, or
  a title-match + cover escape) is a behaviour decision for a
  later slice or the owner: the shapes are genuinely ambiguous
  (a bare title + contradicting artist field cannot distinguish
  a repost from a different artist's same-titled song), the
  floor fails closed by documented design, and a bare
  cover-token escape would re-admit namesake-shaped covers.
  Probe verdicts are in `probe_floor.py` / `probe_floor.txt`.
- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1 (chart-deterministic
  env gap — matplotlib missing, no installs), matplotlib ×1
  (env gap), pass91 ×3 (pandas ×2 env gap, health-loop ×1 —
  slice 236 proved the health-loop test is the same pandas env
  gap). All five are env gaps in this cell.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- The 13 `test_captcha.py` service-path/SSRF failures (slice
  198's note) are unchanged by this slice and remain left for a
  later slice; the sandbox SSRF-blocks `2captcha.com`.
- The 51 pre-existing failures across the other 19
  picklist-exercising files (see the table above) are unchanged
  by this slice and remain left for later slices.
- The one-off `test_failed_edit_falls_back_to_a_fresh_send`
  flake (async fire-and-forget `CardStore.save` race, see the
  picklist table note) is left as-is; a synchronous-flush or
  retrying assertion in that test would be the fix, not anything
  in this slice's scope.

## Files changed

- `tests/test_play_delivery_contract.py` — P1 ×2 re-pinned to
  the floored contract (no pick list for the namesake, exact
  blocked report; the round-trip now delivers the eligible
  re-upload) + new negative control + `REUP` fixture +
  `_BLOCKED_NO_PICK_LINE` / `_REUP_PICK_ROW` constants
  (102 insertions / 10 deletions).
- `README.md` — census re-pin, 3 spots (2,264,129 lines;
  53,335 test functions; branch slice239).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice239).
- `docs/CAPS_SWEEP_SLICE239.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s239/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (target before / after ×3 / negctrl + file before/after
  (play-delivery-contract) + picklist-other before/after ×2 +
  picklist-failures alone + isolated + ava alone + p2 alone +
  commerce before/after + stale + ratchet base/after/regen +
  social plain + isolated (first isolated attempt killed by a
  runtime restart at ~90%, partial txt only, re-run from
  scratch) + neighbours plain + isolated
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_n9_after_iso/` +
  `iso_nmhome_n9_n9_after_iso/` (neighbours isolated homes),
  `iso_home_probe/` + `iso_nmhome_probe/` (clean probe
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_play_delivery_contract.py`
  (negative-control restore source),
  `probe_floor.py` / `probe_floor.txt` (picklist verdicts per
  variant + Ava controls),
  `probe_repin.py` / `probe_repin.txt` /
  `probe_repin2.py` / `probe_repin2.txt` (exact floored `out`,
  first run contaminated by the failure memory, clean re-run),
  `apply_fix.py` (codepoint-derived edit from the probe
  outputs), `regen_after.txt` (live census numbers), `tmp/`
  (pytest TMPDIR).
