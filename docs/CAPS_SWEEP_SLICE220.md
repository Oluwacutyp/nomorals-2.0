# Caps sweep — slice 220: fix the trendops real-render QA marginal-threshold flake

## What this slice did

Closes the trendops render-QA flake first observed by slice 217: the
6 tests in `tests/test_trendops_museum.py` (×4) and
`tests/test_trendops_watchvideo.py` (×2) that assert a real render
passes temporal QA. Slice 217 measured the symptom (the 2.0 s cut's
ratio sits at 1.42 against the 1.8 threshold); this slice re-measured
the mechanism itself and found the ratio is **not a marginal cut — it
is an artifact of the measurement on this fixture**: with the plain
`"cut"` transition the render produces no picture discontinuity at a
cut at all, so the "cut spike" the QA organ looks for is the source
pattern's own activity, and no threshold value separates cut from
no-cut on this fixture (proven: the cut render's 2.0 s ratio, 1.42,
equals the no-cut render's peak ratio, 1.42). The fix is fixture-side,
at the transition: the QA-path renders now use the format's own
supported `"flash"` transition — a white blink at each beat — which is
a real, deterministic, in-render cut marker measuring ~10x with the
1.8 threshold untouched, the no-cut control still failing, and pacing
and motion still passing. No production code is touched; no threshold
is moved; no assertion is loosened. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s220`, base `cf8a3d46`
(slice 219 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s220/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (diagnosed on pristine base before any edit)

All six tests assert `qa["status"] == "pass"` (or its downstream
form: a manifest carrying the pass, a card tagged `qa:pass`, a chat
reply carrying "temporal QA pass") on a real render of a testsrc clip
cut at beats `[1.0, 2.0, 3.0]`
(`nomorals/media/director/watchvideo.py::_decide`, threshold ratio
1.8). Reproduced alone on base 6/6, three times (18/18 failures),
with the exact failure texts `assert qa["status"] == "pass"` /
`assert 'fail' == 'pass'`, and for the chat rig
`assert "temporal QA pass" in text`.

### Mechanism, re-measured (probes `probe_ratios.py`, `probe_attribute.py`)

The render is fully deterministic in this cell: the `[1,2,3]` grid
measures identical ratios in 3/3 standalone probe runs —

| cut | ratio | baseline (median diff) |
|---|---|---|
| 1.0 s | **2.28** | 0.0466 |
| 2.0 s | **1.42** | 0.0466 |
| 3.0 s | **2.09** | 0.0466 |

— confirming slice 217's numbers exactly (1.42 at 2.0 s). The raw
diff series around each cut shows why. The render never splices
discontinuous footage: `_pieces`
(`nomorals/media/trendops/formats.py:311-341`) advances the source
cursor continuously — each piece consumes `interval * speed` seconds
of source starting exactly where the previous piece ended — so a
"cut" in this render is only a speed step plus an effect-cycle change
(`shake` → `punch_zoom` → `beat_pulse` → `shake`), never a picture
jump. The only spike at a boundary is the effect handoff, and its
size is phase luck: the 2.0 s handoff is a 0.0663 frame change, while
the testsrc pattern's own peaks run 0.089–0.111. Three controls prove
the measured ratio carries no cut signal:

1. **Shifted-cut control.** The same cut render, watched at cut
   points where NO cut exists, "finds" cuts there too:
   `[1.5, 2.5, 3.5]` → 2.33 at 3.5 s; `[0.3, 1.3, 2.3, 3.3]` →
   2.31 at 0.3 s and 2.22 at 3.3 s; `[0.8, 1.8, 2.8]` → 1.92 at
   0.8 s. The detector fires on the pattern's peaks wherever they
   fall.
2. **No-cut control.** The same footage rendered with
   `cut_rule="none"` and watched at `[1,2,3]` peaks at
   1.41 / 1.14 / **1.42** (baseline 0.0783). The no-cut peak at
   3.0 s (1.42) equals the cut render's 2.0 s ratio (1.42) — the
   classes overlap exactly. In raw diffs the cut render's 2.0 s max
   (0.0663) is *smaller* than the no-cut render's max near 2.0 s
   (0.0893): the cut adds nothing measurable there.
3. **Attribution.** A flat ramp (no speed step at all) measures
   2.19 / 1.35 / 2.08 — nearly identical to the default render, so
   the speed step contributes nothing. A uniform effect cycle
   (all segments `shake`) collapses the ratios to 1.19 / 0.58 /
   1.29 — so the spike signal is the effect handoff alone, and the
   `punch_zoom` → `beat_pulse` handoff at 2.0 s is simply the weak
   one. The baseline itself is grid-dependent: the same footage
   measures a median of 0.0466 at grid `[1,2,3]`, 0.0176 at
   `[0.5,2.0,3.5]`, 0.0652 at `[1.5,2.0,2.5]`, and 0.0783 with no
   cuts — a 4.4x swing from the grid alone.

### Why the threshold cannot be calibrated (and was not moved)

There is **no threshold value that separates the classes on this
fixture**: any bar at or below 1.42 admits the no-cut render (its
peaks are 1.41/1.42), breaking `test_no_cut_render_fails_cuts`,
and any bar above 1.42 fails the real 2.0 s cut. Lowering `CUT_RATIO`
is therefore ruled out by measurement, not by preference — and a
local-baseline variant of the measurement was considered and
rejected on the same evidence: the pattern's own peaks sit next to
quiet stretches, so a local baseline would fire on no-cut footage
too. The gate (`CUT_RATIO = 1.8`, `CUT_FLOOR`, the no-cut negative
control) is untouched.

### Two candidate fixture fixes, measured — one ruled out

- **Calmer source (ruled out).** A slow zoompan over a single
  testsrc frame still fails at 2.18 / 1.38 / 2.11 with `motion`
  failing — the effects, not the source pattern, dominate the diff
  series (uniform-`shake` baseline 0.0755 vs cycling-effects
  0.0466), so calming the source does not separate the classes.
- **Visible cut marker (adopted).** The format's own supported
  `"flash"` transition (white blink at the cut,
  `nomorals/media/edit_engine/transitions.py`) measures
  **9.92 / 10.13 / 10.16** (baseline 0.0498), pacing pass, motion
  pass; `"dip"` (black blink) measures 10.18 / 9.91 / 10.0. The
  no-cut control is unchanged at 1.41 / 1.14 / 1.42 and still fails.
  The blink is a deterministic in-render artifact at the cut, not
  phase luck — ~5.5x headroom over the 1.8 bar.

### Why the flash transition is scoped to the moving-footage renders

A blink is frame variation, so it must never reach the
solid-red controls: solid red rendered with `"flash"` flips from
`qa_unavailable` ("no measurable frame variation") to `fail`
("frozen segment(s)"), measured in `probe_solid_flash.py`. The
flash transition is therefore applied only where the test asserts a
real QA pass on moving footage; the solid-red tests keep the plain
`"cut"` transition, and the no-cut control keeps it too.

## Fix

Test-fixture only, 4 sites, no production code, no threshold change:

- `tests/test_trendops_museum.py::_render` (`:79-95`): registers
  `_test_format(transitions="flash")` when the clip is the moving
  testsrc footage, `"cut"` otherwise — the solid-red control
  (`test_solid_clip_manifest_says_unavailable`) keeps `"cut"`.
- `tests/test_trendops_museum.py::_RuntimeRig.setUp` (`:290-296`):
  seeds the flash format — the rig's only test asserts the QA
  verdict is a real pass, and no solid-red control lives in it.
- `tests/test_trendops_watchvideo.py::TestWatchRealRender.test_real_cut_passes`
  (`:118-127`): registers the flash format.
- `tests/test_trendops_watchvideo.py::_ChatRig.test_reply_carries_qa_pass`
  (`:319-328`): re-registers the same `testcut` slug with the flash
  transition before applying. The seeded `"cut"` format stays in
  `setUp` for `test_reply_silent_when_unmeasurable` (solid red must
  stay unmeasurable); `FormatLibrary.save` is an atomic upsert, so
  the re-registration replaces the seeded format for this test only.

The docstring calibration in `watchvideo.py` (real cuts 2.23x–4.92x,
no-cut peak 1.41x, bar at 1.8x) is left as-is: the flash render's
cuts now measure ~10x, comfortably inside "real cuts clear the bar",
and the no-cut peak is still 1.42x. The comments at each site record
the measured reason, so the next reader does not "fix" it back to
`"cut"`.

## Before / after

### Target tests (the 6)

| | alone (before, 3×) | alone (after, 10×) |
|---|---|---|
| result | **fail 6/6, 6/6, 6/6** (18/18) | **pass 6/6 in all 10 runs** (60/60, 0 failures) |

Re-measured ratios after the fix (probe `probe_fixes.py`, flash
transition): cuts **9.92 / 10.13 / 10.16** at 1.0 / 2.0 / 3.0 s
(baseline 0.0498), pacing pass, motion pass; no-cut control still
1.41 / 1.14 / 1.42 and still fails. (Before: 2.28 / 1.42 / 2.09,
baseline 0.0466.)

Negative control: the fixed tests fail on the base fixture — the
three 6/6-fail before-runs above are on the pristine base tree, and
the in-file negative controls still behave: `test_no_cut_render_fails_cuts`
still fails the cuts leg with all three cuts missing, and both
solid-red tests still report `qa_unavailable`.

### Touched files in full

| file | before (base) | after |
|---|---|---|
| `tests/test_trendops_museum.py` + `tests/test_trendops_watchvideo.py` (24 tests) | 18 passed / **6 failed** | **24 passed / 0 failed** |

The 6 before-failures are exactly the flake; no other test in either
file flips in either direction.

### Social organ tests (49 files, slice-165 definition)

| | slice 219 after (plain) | after plain | after isolated (retry) |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1028 / 8 / 1 (+1 error) | **1034 / 2 / 1 (+1 error)** | **1034 / 2 / 1 (+1 error)** |
| failure set | 8 + 1 error | **s219-after minus exactly the 6 trendops tests** | **identical to plain after** |

Plain: 1081 s (~18m01s), single attempt. Isolated: see the restart
note below; the completed retry took 983 s (~16m23s).

The failure-set diff against slice 219's plain after-set is exactly
the six trendops lines out — nothing else moves in either direction.
Plain and isolated failure sets are identical modulo the failset
extractor's path header line.

Remaining failures in the set (2 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

### Service-restart note (isolated run)

The first isolated attempt was killed by a runtime restart ~18m31s
in (partial log, ~90% progress, no junitxml). Per the guard it was
retried once from scratch (partial outputs deleted first) and the
retry completed cleanly; the retry is the isolated run reported
above. Both attempts are reported here honestly; no partial run is
reported as complete. The killed attempt's partial progress line
showed the same shape (2 failures + 1 error, no trendops failure
visible in its completed portion), but that is not counted as a run.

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

## Ruff on the touched files

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_trendops_museum.py` | clean | **clean** |
| `tests/test_trendops_watchvideo.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix re-registers a test
format's transition and adds comments — so
`tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state is exactly its base state: it fails only on
the pre-existing drift — `tests/test_games_economy_branch.py:
11 direct clock reads, above baseline 9` — slice 212's note,
out of scope for this slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s220/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s220/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s220/tmp`.

- Exit code: **0**, single attempt, ~234 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (Devon runs on the scripted mock
  provider) and the native-libs-not-built INFO lines
  (pure-Python fallbacks).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–219. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s220/doctor.log`.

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
as slices 218–219). Per the slice-57 lesson, all 6 were moved
(not deleted) to
`~/workspace/cap-sweep-scratch/s220/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was. (No `claims.db-shm` / `claims.db-wal` sidecars appeared in
the file diff this time.)

## Census

Regen was required: the fix adds net +3 non-blank,
non-comment lines to the test files, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs`
(`'2,263,731 non-blank' not found`, README still pinned
2,263,728). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,728 → **2,263,731** (+3), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice220`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The trendops flake is now closed. The remaining social-organ
failures: **2 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 218's `tests/test_ws3p1_measurement_spine.py::TestEnsureJobs`
  ×2 (`test_metrics_job_registers_routine_and_idempotent`,
  `test_weekly_content_ensure_untouched`) — same stale exact-dict
  shape on the sibling registrars; a later slice owns them.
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

## Files changed

- `tests/test_trendops_museum.py` — the QA-path renders use the
  flash transition for moving footage (solid-red control keeps
  `"cut"`); the runtime rig seeds the flash format (23 insertions
  / 2 deletions, comments included).
- `tests/test_trendops_watchvideo.py` — `test_real_cut_passes`
  registers the flash format; `test_reply_carries_qa_pass`
  re-registers it for that test only (21 insertions / 1 deletion,
  comments included).
- `README.md` — census re-pin, 3 spots (2,263,731 lines;
  branch slice220).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice220).
- `docs/CAPS_SWEEP_SLICE220.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s220/` —
  `probe_ratios.py` (base ratio re-measurement + grid sweep),
  `probe_attribute.py` (shifted-cut control, flat-ramp and
  uniform-effect attribution), `probe_fixes.py` (calm-source,
  flash, dip candidates + no-cut controls),
  `probe_solid_flash.py` (solid-red + flash flips to fail),
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` / `run_six.sh` (repeat runners), `runs/` (social
  plain + isolated retry + neighbours + files before/after +
  six before ×3 / after ×10 + stale + ratchet `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 6 moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
