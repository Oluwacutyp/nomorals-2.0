# Caps sweep — slice 237: re-pin the play-delivery stale plain-header pins and triage the file

## What this slice did

Fixes the one fixable cluster in `tests/test_play_delivery_contract.py`
— the cluster-A stale plain-header pin (`_LIFESTYLE_LINE`), ×2 — and
triages the file's other 4 failures with probe-proven root causes.
The test-only re-pin follows the slice-231 cluster-A pattern: the
constant is re-pinned to the true card at the same strength (the live
render is the design system's styled forms — double-struck header,
script title/artist — plus a save-hint line production now appends),
with one new negative control proving the pin discriminates the true
render from the stale plain forms. No production code is touched. No
other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s237`, base `05db090f`
(slice 236 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s237/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## Triage — the 6 play-delivery failures on pristine base

File alone on pristine base (`runs/play_before.txt` / `.xml`):
**19 collected, 13 passed / 6 failed / 0** — the recorded 6, failset
identical to slice 236's (verified by a real diff of the
failset-extractor output, 6 lines each). Exact errors below, each
reproduced alone.

| # | Test | Exact error (base) | Cluster / root cause |
|---|---|---|---|
| 1 | `test_blocked_match_namesake_not_sent_picklist_offered` | `assert "Ya Man Ain't Me" in out` — `out` is `couldn't download “Lifestyle (YA MAN)” from any source.\n1 match blocked.\n<blockquote expandable>⚠ found “Lifestyle (YA MAN)” — Ayo Maff on SoundCloud — but couldn't download it (This video is DRM protected).</blockquote>` — no pick list at all | **P1 — picklist relevance floor (not fixed).** Probe `probe_other4.py`: `pick_list_eligible("Ya Man Ain't Me", "Cover Crew", "Lifestyle (YA MAN)", "Ayo Maff") == False` — the namesake shares title tokens (confidence 0.571) but names a contradicting artist, so the owner-report 2026-12-06 floor (`nomorals/media/picklist.py:825`, "does not name a different artist") keeps it off the list. Production deliberately no longer offers the namesake as a pick; the test pins the pre-floor behaviour. A behaviour decision for a later slice, not a re-pin. |
| 2 | `test_namesake_skipped_real_match_sent` | `assert out == _LIFESTYLE_LINE` — diff: `- 💥 Devon music engine 💥` / `+ 💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥`, `- ♪ Ｌｉｆｅｓｔｙｌｅ （ＹＡ ＭＡＮ） ♫` / `+ ♪ ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) ♫`, `- 🎤 Ayo Maff`, plus a missing save-hint line before the footer | **A — stale pins (FIXED, ×2).** See diagnosis below. |
| 3 | `test_blocked_on_a_sent_from_c_report_names_block` | `rt.gateway.send_file.assert_called_once()` — `Expected 'send_file' to have been called once. Called 0 times.` | **P2 — rig gap: mocked landed filename fails the song-identity verdict (not fixed).** Probe: `full_track_verdict("/tmp/yt-real.mp3", expected_title="Lifestyle (YA MAN)", expected_artist="Ayo Maff")` → `('rejected', "the file's tags name a different track (yt-real) — not Lifestyle (YA MAN) by Ayo Maff")`, while `/tmp/real.mp3` → `('unverified', …)` (passes the gate). The mocked download's path names a different track, so production refuses the send — the run's own journal confirms it (`youtube-search — downloaded a clip, not the track (the file's tags name a different track (yt-real) …)`). Same mechanism as slice 222's layer 2; the fix is a later slice renaming the mocked path so it names the track. |
| 4 | `test_picklist_choice_delivers_the_chosen_candidate` | `token = re.search(r"pick:([0-9a-f]{8})", out).group(1)` — `AttributeError: 'NoneType' object has no attribute 'group'` | **P1 — same root as #1 (not fixed).** No pick list is produced (namesake excluded by the floor), so there is no `pick:` token to extract; the test depends on #1's outcome. |
| 5 | `test_template_filename_replaced_by_real_identity` | `assert caption == _LIFESTYLE_LINE` — same diff as #2 | **A — stale pins (FIXED).** Same cluster, same constant. |
| 6 | `test_e2e_namesake_chain_pick_real_match_sent` | `rt.gateway.send_file.assert_called_once()` — `Called 0 times` (the `attempted == [YT_REAL path]` pin just above it passes) | **P2 — same root as #3 (not fixed).** The chain attempts the right source, but the mocked landed `/tmp/yt-real.mp3` is rejected by the same identity verdict, so the send never happens. |

Clusters by root cause: **A stale pins ×2** (fixed) · P1 picklist
floor ×2 · P2 identity-verdict rig gap ×2. No failure in the file
is an env gap, and none shares the `_LIFESTYLE_LINE` root cause
beyond the two fixed — the other 4 fail on different assertions
before any `_LIFESTYLE_LINE` comparison is reached (or, for #3/#6,
on the send the verdict refuses).

## Diagnosis — cluster A (the fix)

The two fixed tests pin the delivered caption via the shared
`_LIFESTYLE_LINE` constant, which still describes the old render:
a plain header, a fullwidth title, a plain artist, and no save
hint. The live render, probe-printed on pristine base (probe
`probe_render.py`, worktree `nomorals.__file__` asserted, both
target paths — namesake-skipped and template-filename — asserting
the identical `out` before use), is:

```
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥
✦•┈๑⋅⋯ ⋯⋅๑┈•✦
♪ ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) ♫
🎤 𝒜𝓎ℴ ℳ𝒶𝒻𝒻
(^～^;ゞ ♪
✦•┈๑⋅⋯ ⋯⋅๑┈•✦

🎛 Versions: Reverb · Nightcore · Slowed · Sped up — tap below, or type /play Lifestyle (YA MAN) reverb
📜 Lyrics: tap below, or type /play lyrics Lifestyle (YA MAN)
💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save to this song
Powered by peacethefirst
```

Line-by-line against the old constant: lines 0/2/5/6/7/8/9 identical;
line 1 header plain → double-struck; line 3 title fullwidth →
script (ASCII parens survive: `(𝒴𝒜 ℳ𝒜𝒩)`); line 4 artist plain →
script; and a NEW line 10, the save hint
(`💾 Save · ▶️ Similar · ▶️ Preview: tap below, or reply /save to
this song`), before the footer. Four stale lines in one constant,
one root cause — production's render moved on and the pin did not.

Every glyph was verified character-by-character from the probe
print, never typed from memory: the header codepoints are exactly
slice 222's probe-verified set (`𝔻` U+1D53B, `𝔼` U+1D53C, `𝕍`
U+1D54D, `𝕆` U+1D546, `ℕ` U+2115, `𝕄` U+1D544, `𝕌` U+1D54C, `𝕊`
U+1D54A, `𝕀` U+1D540, `ℂ` U+2102, `𝔾` U+1D53E); the title's
script letters include `ℒ` U+2112, `ℯ` U+212F, `𝒴` U+1D4B4, `ℳ`
U+2133; the artist's include `𝒜` U+1D49C, `ℴ` U+2134. The
re-pinned strings were generated by a script from the live `out`
(`apply_fix.py`), and the script cross-checked them against the
design system (`design.header("Devon music engine")` and
`design.name("Lifestyle (YA MAN)")` / `design.name("Ayo Maff")`
are substrings of the re-pinned lines).

Evidence for production being right (the styled render is the
settled contract, pinned by passing suites):

1. `tests/test_gapfix_music_engine_v2.py:41` pins the whole card
   literally — double-struck header, script title, script artist
   (`🎤 ℳ83`) — and passes.
2. `tests/test_music_card_fix.py` pins `𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼`
   in captions throughout, and passes.
3. `tests/test_design_system.py:48-49` pins
   `header("Devon music engine") == "𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼"`,
   and passes.
4. Slice 231 re-pinned the same cluster in
   `tests/test_gapfix_music_engine.py` to the identical styled
   forms, and those tests pass.

Classification (slice-186 way): **(b) the tests pin a wrong /
superseded expectation** — production is the right side.

## Fix

Test-only, `tests/test_play_delivery_contract.py`
(41 insertions / 14 deletions, 1 file):

- **`_LIFESTYLE_LINE` re-pinned to the live card**: header →
  `"💥 𝔻𝔼𝕍𝕆ℕ 𝕄𝕌𝕊𝕀ℂ 𝔼ℕ𝔾𝕀ℕ𝔼 💥"`, title →
  `"♪ ℒ𝒾𝒻ℯ𝓈𝓉𝓎𝓁ℯ (𝒴𝒜 ℳ𝒜𝒩) ♫"`, artist →
  `"🎤 𝒜𝓎ℴ ℳ𝒶𝒻𝒻"`, and the save-hint line added before the
  footer. The constant's header comment now names the save hint
  and records the slice-237 re-pin. Same strength: the two tests
  still assert exact equality of the whole delivered line.
- **New negative control**
  `test_card_header_is_double_struck_not_plain`: the delivered
  line carries the double-struck header, the script title, the
  script artist and the save-hint line, and the plain forms are
  absent (`"💥 Devon music engine 💥" not in out`,
  `"♪ Ｌｉｆｅｓｔｙｌｅ （ＹＡ ＭＡＮ） ♫" not in out`,
  `"🎤 Ayo Maff" not in out`). If production ever rendered plain
  again, this fails — the re-pin is not vacuous. It adds no clock
  read, so the clock ratchet needs no re-pin.

No production file touched. No limit, cap, or behaviour changed.
No test deleted, no assertion loosened — the two fixed tests assert
the same whole-line equality, at the styled forms the render
actually carries. The other two `_LIFESTYLE_LINE` assertions in
the file (`test_blocked_on_a_sent_from_c_report_names_block:316`,
`test_e2e_namesake_chain_pick_real_match_sent:565`) are unchanged
and still fail earlier for their own P2 reason — the re-pin does
not mask them. No other stale plain-header pin remains in the file:
the only remaining plain "Ayo Maff" / "Lifestyle (YA MAN)"
strings are input data (queries, candidate dicts, `MATCH`), not
render pins.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_namesake_skipped_real_match_sent` | **0 / 1** (`assert out == _LIFESTYLE_LINE`) | **1 / 1** | **1 / 1** | **1 / 1** |
| `test_template_filename_replaced_by_real_identity` | **0 / 1** (`assert caption == _LIFESTYLE_LINE`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new negative control `test_card_header_is_double_struck_not_plain` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

(Three after-runs, all 3/3.)

Negative control: the fixed file was copied to scratch, the
base blob restored over the worktree copy via
`git show 05db090f:tests/test_play_delivery_contract.py` (no
stash), the original targets re-run — **both fail again with the
identical symptom** (`assert out == _LIFESTYLE_LINE` at :289,
`assert caption == _LIFESTYLE_LINE` at :431). The fixed file was
then restored from the scratch copy; `git diff --stat` back to
exactly the fix (1 file, 41 insertions / 14 deletions). The
re-pin is what flips the tests.

### Touched file in full

| File | before | after |
|---|---|---|
| `tests/test_play_delivery_contract.py` (19 → 20 tests, +1 negative control) | 13 / 6 / 0 | **16 / 4 / 0** |

The 4 remaining are the triage leftovers in this file (P1 ×2,
P2 ×2) — the failset diff against before is exactly the 2 fixed
tests, no other flip.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty — no test flipped in either direction** |

The before run reproduces slice 236's after-set exactly
(298:293/5/0, failset identical apart from the extractor header
path). The 5 remaining failures are the triage leftovers,
unchanged: camel ×1, matplotlib ×1, pass91 ×3 (pandas ×2,
health-loop ×1 — all env gaps, no installs).

### Social organ tests (49 files, slice-165 definition)

| | slice 236 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 236's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 236's isolated after set |

Plain run: ~17m09s (1028.673 s), single attempt, completed cleanly.
Isolated run: ~19m01s (1141.283 s), single attempt, completed cleanly.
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
| skip | `test_9_boomplay_search_live` (http_403) | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the
worktree):

| file | base | after |
|---|---|---|
| `tests/test_play_delivery_contract.py` | 1 pre-existing I001 (import block unsorted: the multi-line `picklist` import, lines 31-32) | **same 1 pre-existing I001 — no new finding** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the re-pin changes string
assertions and the new control calls `_play_send_with_fallthrough`
directly — so `tests/test_no_direct_clock.py` needs no re-pin
and was not re-pinned. Its state: **2/2 at base and after**
(slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s237/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s237/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s237/tmp`.

- Exit code: **0**, single attempt, ~220 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–236. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s237/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain runs.
The plain pytest runs leaked 6 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s237/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds a net +18 non-blank,
non-comment lines and +1 test function, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,334 test
functions`, docs still said `53,333`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,069 → **2,264,087** (+18), test
functions 53,333 → **53,334** (+1), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,367, `nomorals/` files
3,280 — all unchanged. README.md updated in 3 spots and
`docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice237`, same date 2026-12-21) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining play-delivery failures, unchanged by this slice
  (**4 failures, 0 errors**): P1 ×2 — the picklist relevance
  floor (owner report 2026-12-06) excludes the namesake as a
  pick, so `test_blocked_match_namesake_not_sent_picklist_offered`
  and `test_picklist_choice_delivers_the_chosen_candidate` pin
  pre-floor behaviour; P2 ×2 — the mocked `/tmp/yt-real.mp3`
  landed path fails the song-identity verdict, so
  `test_blocked_on_a_sent_from_c_report_names_block` and
  `test_e2e_namesake_chain_pick_real_match_sent` never reach the
  send. Classifications and probe evidence in the triage table
  above; both need a later slice's call (P1 is a behaviour
  decision, P2 a mock-path rename in the slice-222 pattern).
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

- `tests/test_play_delivery_contract.py` — `_LIFESTYLE_LINE`
  re-pinned to the styled card (double-struck header, script
  title/artist, save-hint line) + new double-struck negative
  control (41 insertions / 14 deletions).
- `README.md` — census re-pin, 3 spots (2,264,087 lines;
  53,334 test functions; branch slice237).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice237).
- `docs/CAPS_SWEEP_SLICE237.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s237/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after + target before/after
  ×3 + negctrl + file before/after (play-delivery-contract)
  + stale before/after + stale after-regen + ratchet base/after
  + social plain + isolated + neighbours plain + isolated
  `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blob + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_neighbours_after_iso/` +
  `iso_nmhome_n9_neighbours_after_iso/`
  (neighbours isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_play_delivery_contract.py`
  (negative-control restore source),
  `probe_render.py` / `probe_render.txt` (live card, per-line
  diff vs the old constant, codepoints),
  `probe_other4.py` / `probe_other4.txt` (picklist floor +
  identity verdict for the other 4),
  `apply_fix.py` / `apply_fix.txt` (codepoint-derived edit),
  `regen_after.txt` (live census numbers), `tmp/` (pytest TMPDIR).
