# Caps sweep — slice 238: fix the play-delivery identity-verdict rig paths

## What this slice did

Closes the one fixable cluster left in
`tests/test_play_delivery_contract.py` — the P2 identity-verdict
rig gap ×2 (slice 237's triage): the mocked landed file
`/tmp/yt-real.mp3` names a different track ("yt-real"), so the
song-identity verdict rejects it and the send never happens. The
fix renames the mocked path the slice-222 way, to
`/tmp/Lifestyle (YA MAN).mp3` — a filename that names the track
under test, which the verdict accepts as unverified
(`ok=True`, no cover claim). No production code is touched. The
verdict still runs, still rejects a genuinely mismatched track,
and the full production path (render → verdict → send/deliver)
is still exercised; the delivery assertions stay at full
strength. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s238`, base `0b7aa20a`
(slice 237 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s238/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note),
isolated runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

Both P2 tests reproduced alone and as a full file on pristine
base. Exact failures:

| Test | Exact error (base) |
|---|---|
| `test_blocked_on_a_sent_from_c_report_names_block` | `rt.gateway.send_file.assert_called_once()` — `Expected 'send_file' to have been called once. Called 0 times.` |
| `test_e2e_namesake_chain_pick_real_match_sent` | Same — `send_file` called 0 times (the `attempted == [YT_REAL path]` pin just above it passes). |

The run's own journal names the cause
(`test_blocked_on_a_sent_from_c_report_names_block`, caplog):
`youtube-search — downloaded a clip, not the track (the file's
tags name a different track (yt-real) — not Lifestyle (YA MAN)
by Ayo Maff)`.

The mechanism, traced from the code read
(`nomorals/media/library.py:263` `full_track_verdict` →
`_tag_evidence`): when a file has no embedded tags,
`read_metadata` falls back to the filename stem as the file's
title, and a stem with at least two informative words counts as
tag evidence. "yt-real" normalises to two informative words
("yt", "real") — a different track's name — so the verdict
returns `('rejected', "the file's tags name a different track
(yt-real) — not Lifestyle (YA MAN) by Ayo Maff")`, and
production refuses the send. "real" alone is a single
informative word — absence of evidence, not a different track —
which is why the sibling tests' `/tmp/real.mp3` passes. This is
the same mechanism as slice 222's layer 2
(`test_gapfix_music_engine_v2.py`, "real-reverb" rejected,
`/tmp/real.mp3` accepted).

Probe-verified on pristine base (`probe_verdict.py`,
`nomorals.__file__` asserted), expected title
"Lifestyle (YA MAN)", expected artist "Ayo Maff":

| Mocked path | `full_track_verdict` |
|---|---|
| `/tmp/yt-real.mp3` (base) | `('rejected', "the file's tags name a different track (yt-real) — not Lifestyle (YA MAN) by Ayo Maff")` |
| `/tmp/real.mp3` (control) | `('unverified', 'no full-track duration on record to check against')` |
| `/tmp/Lifestyle (YA MAN).mp3` | `('unverified', 'no full-track duration on record to check against')` |
| `/tmp/Ayo Maff - Lifestyle (YA MAN).mp3` | `('unverified', 'no full-track duration on record to check against')` |

`title_claims_cover` is False on every candidate — no cover
claim on any of them. The send-chain probe (`probe_send.py`,
`_play_send_with_fallthrough` with the renamed path, DRM-blocked
SoundCloud first): `/tmp/Lifestyle (YA MAN).mp3` →
`sent=True`, exactly 1 `send_file` call, path sent as-is
(`('telegram', 'telegram:12345', '/tmp/Lifestyle (YA MAN).mp3')`),
caption `== _LIFESTYLE_LINE`, `out == _LIFESTYLE_LINE`. The
verdict still runs on the renamed path and would still reject a
genuinely mismatched name — the rig change is neutral, not a
bypass.

Probe-contamination note (caught and cleaned, not hidden): the
first `probe_artist_prefix.py` run — direct probes, no pytest
fixture, real home — showed the artist-prefixed path failing
with "2 matches blocked". That was NOT the filename: the
earlier `probe_send.py` run had recorded the SoundCloud and
YouTube fixture URLs as failed in the durable download-failure
memory (`~/.nomorals/failures/media-download-failures.json`,
six-hour window), so the fall-through skipped both links before
any download call, and the positional `side_effect` list then
fed the DRM-fail dict to the YouTube call. Re-run with isolated
`HOME`/`NM_HOME` (`probe_artist_prefix_clean.txt`): the
artist-prefixed path sends fine (`sent=True`, full
`_LIFESTYLE_LINE` out). The two entries my un-isolated probes
wrote to the real-home store (ts 1797863334.069677 and
.227622, the SoundCloud + YouTube fixture URLs) were removed
again and the store's total restored 571 → 569 at that point
(see Real-home note). The plain-`Lifestyle (YA MAN).mp3` name
was chosen over the artist-prefixed one: it is the direct
slice-222 analogue (the filename names the track, nothing
more), and it is the name the send probe verified end to end.

## Fix

Test-only, `tests/test_play_delivery_contract.py`
(11 insertions / 4 deletions, 1 file):

- `test_blocked_on_a_sent_from_c_report_names_block` (:305-310,
  :318): the mocked download's landed path
  `/tmp/yt-real.mp3` → `/tmp/Lifestyle (YA MAN).mp3`, and the
  send assertion pins the new path. A comment records why (the
  old name names a different track, the verdict rejects it; the
  new name passes as unverified) and cites the slice-222
  pattern.
- `test_e2e_namesake_chain_pick_real_match_sent` (:578-583,
  :595): the same rename in the mocked download return and in
  the send assertion, with a comment pointing at the first
  test's explanation.

No assertion loosened: both tests still assert
`send_file` called exactly once, the exact landed path in the
send call, `sent is True`, and the full `_LIFESTYLE_LINE`
delivery (`out == _LIFESTYLE_LINE` in test 1,
`job.result.get("text") == _LIFESTYLE_LINE` in test 2) — plus
test 1's journal pins (DRM block named, `"downloaded ✓"`) and
test 2's `attempted == [YT_REAL["path"]]` pin, all unchanged.
No production file touched. No limit, cap, or behaviour
changed. No test deleted. The verdict is never stubbed and the
identity check is never disabled.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_blocked_on_a_sent_from_c_report_names_block` | **0 / 1** (`send_file` called 0 times) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_e2e_namesake_chain_pick_real_match_sent` | **0 / 1** (`send_file` called 0 times) | **1 / 1** | **1 / 1** | **1 / 1** |

(Three after-runs, all 2/2.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show 0b7aa20a:tests/test_play_delivery_contract.py` (no
stash), the original targets re-run — **both fail again with
the identical symptom** (`send_file` called 0 times ×2; the
journal again carries `the file's tags name a different track
(yt-real) — not Lifestyle (YA MAN) by Ayo Maff`). The fixed
file was then restored from the scratch copy;
`git diff --stat` back to exactly the fix (1 file,
11 insertions / 4 deletions). The rename is what flips the
tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_play_delivery_contract.py` (20 tests) | 16 / 4 / 0 | **18 / 2 / 0** |

The 2 remaining are the triage leftovers in this file (P1
picklist floor ×2) — the failset diff against before is
exactly the 2 fixed tests, no other flip.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty** (only the extractor header path differs) |

The before run reproduces slice 237's after-set exactly
(298:293/5/0, failset identical). The 5 remaining failures
are the triage leftovers, unchanged: camel ×1, matplotlib
×1, pass91 ×3 (pandas ×2, health-loop ×1 — all env gaps, no
installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 237 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 237's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 237's isolated after set |

Plain run: ~18m20s (1100.171 s), single attempt, completed
cleanly. Isolated run: ~19m27s (1167.346 s), single attempt,
completed cleanly. No test flips in either direction —
expected: this slice touches no production code and no
social-set file.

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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | same |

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

No clock reads added or removed — the rename changes mocked
paths and send assertions — so `tests/test_no_direct_clock.py`
needs no re-pin and was not re-pinned. Its state: **2/2 at base
and after** (slice 229 closed the drift; pinned total
unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s238/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s238/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s238/tmp`.

- Exit code: **0**, single attempt, ~4m56s (296.065 s),
  captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–237. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s238/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s238/realhome_leaked/`. Final
file-list diff vs the before snapshot: nothing — the real home
is exactly as it was by file list.

Content note (one store file, handled explicitly): my two
un-isolated direct probes wrote 2 entries into
`~/.nomorals/failures/media-download-failures.json` (the
SoundCloud + YouTube fixture URLs, ts 1797863334.069677 and
.227622) — both were removed again and the store total
restored 571 → 569 before any commit. The plain neighbours
run then recorded 2 genuine entries of its own (Boomplay
search `site_error`, ts 1797866510.2384865 and .9447389),
bringing the store to total 571 / 524 entries; those are the
suite's own recordings from a required plain run, not probe
pollution, and were left in place. No fixture-URL entry from
my probe window remains in the store.

## Census

No regen needed: the fix is a net **0** non-blank,
non-comment lines (four 1-for-1 path replacements; the 7
added lines are comments) and adds no test function, so the
counts do not move.
`tests/test_stale_numbers.py` **7/7 at base and after** (it
was 7/7 at base too — slices 222–224, 226–228, 230–235, 237
needed regen; this slice, like 229 and 236, needs none).
`tests/test_no_direct_clock.py` **2/2 at base and after**.

## Leftovers

- The remaining play-delivery failures, unchanged by this slice
  (**2 failures, 0 errors**): P1 ×2 — the picklist relevance
  floor (owner report 2026-12-06) excludes the namesake as a
  pick, so `test_blocked_match_namesake_not_sent_picklist_offered`
  and `test_picklist_choice_delivers_the_chosen_candidate` pin
  pre-floor behaviour. A behaviour decision for a later slice,
  not a re-pin.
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

## Files changed

- `tests/test_play_delivery_contract.py` — the mocked landed
  path renamed `/tmp/yt-real.mp3` →
  `/tmp/Lifestyle (YA MAN).mp3` in both P2 tests (mock return
  + send assertion each) with explanatory comments
  (11 insertions / 4 deletions).
- `docs/CAPS_SWEEP_SLICE238.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s238/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (target before / after ×3 / negctrl + file before/after
  (play-delivery-contract) + commerce before/after + stale +
  ratchet base/after + social plain + isolated + neighbours
  plain + isolated `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_n9_after_iso/` +
  `iso_nmhome_n9_n9_after_iso/` (neighbours isolated homes),
  `iso_home_probe/` + `iso_nmhome_probe/` (clean probe
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_after_probes.txt` (post-probe snapshot) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_play_delivery_contract.py`
  (negative-control restore source),
  `probe_verdict.py` / `probe_verdict.txt` (verdict per
  candidate path), `probe_send.py` / `probe_send.txt`
  (send-chain with the renamed path),
  `probe_artist_prefix.py` / `probe_artist_prefix.txt` /
  `probe_artist_prefix_clean.txt` (artist-prefixed probe:
  contaminated run + clean isolated re-run),
  `tmp/` (pytest TMPDIR).
