# Caps sweep — slice 201: freeze the clock in `RunsTapTests::test_open_tap_matches_typed`

## What this slice did

Closes the one timing flake slice 165 left open:
`tests/test_board_button_taps.py::RunsTapTests::test_open_tap_matches_typed`
— the `/runs <n>` tap-vs-typed comparison. The test is fixed at the
cause (both renders read one frozen instant), the byte-exact
assertion stands, and no production code is touched. No other queue
item touched; the 46 pre-existing social-organ failures are
untouched (failure set identical before/after, see below).

Worktree `~/workspace/nomorals-2.0-gc-s201`, base `4e8695aa`
(slice 200 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s201/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The failure (at base, reproduced)

Alone at base, 20 runs (`runs/alone_base_20.txt`): **7 failed /
13 passed (35% failure rate)** — the flake fires in-process, no
loaded box needed. A captured failing run
(`runs/fail_capture_1.txt`):

```
E       AssertionError: "🗞️ *[1249 chars]s: 1.5; alive: no; heartbeat_age_s: 1797721483[353 chars]𝗿𝘀𝘁_"
        != "🗞️ *[1249 chars]s: 1.6; alive: no; heartbeat_age_s: 1797721483[353 chars]𝗿𝘀𝘁_"
tests/test_board_button_taps.py:608: AssertionError
```

## Diagnosis (with the captured diff, not the label)

The full tap-vs-typed diff, captured by the probe
(`probe_diff.py`, 0.15 s sleep between the two renders to force the
boundary — `probe_diff.py` output):

```diff
-  liveness — status: running; created_at: 2026-12-19 23:00; updated_at: 2026-12-19 23:00; age_s: 1.6; alive: no; heartbeat_age_s: 1797721233.4; process_alive: no
+  liveness — status: running; created_at: 2026-12-19 23:00; updated_at: 2026-12-19 23:00; age_s: 1.7; alive: no; heartbeat_age_s: 1797721233.6; process_alive: no
```

The whole output is byte-identical except that one `liveness`
line, and on it exactly two fields differ — both live-clock
values rounded to 0.1 s:

| Field | Tap | Typed | Source |
|---|---|---|---|
| `age_s` | 1.6 | 1.7 | `run_ticket._age(now, mission.updated_at)` — `round(now - updated_at, 1)`, `run_ticket.py:286-293`, with `now = time.time()` taken fresh per render in `ticket_for` (`run_ticket.py:1320`) |
| `heartbeat_age_s` | 1797721233.4 | 1797721233.6 | `mission_liveness` (`missions/mission.py:111-118`) — `round(time.time() - hb.at, 1)`; this fixture mission carries no heartbeat, so `hb.at` falls back to `0.0` and the age is the epoch itself (~1.79e9 s) |

Each `/runs <n>` render re-runs the whole board build
(`_control_runs` → `_runs_board` → `board_rows` → `ticket_for`),
so the tap render and the typed render read the wall clock at two
different instants. Whenever a 0.1 s rounding boundary falls
between those two reads, one of the two fields flips and the
byte-equality assertion fails. Slice 165's quoted values
(`6101.3` vs `6101.4`) are the same mechanism on a live-clock
field differing by one rounding step; the magnitude differs by run
context (which field's boundary is crossed and what the
heartbeat/age values happen to be), the cause does not.

Deterministic proof of the mechanism (`probe_skew.py`, no waiting
on the stochastic boundary):

- **skew** — clock frozen at `1790000000.04` for the tap render
  and `1790000000.19` for the typed render: outputs DIFFER, on
  the `liveness` line only
  (`heartbeat_age_s: 1790000000.0` vs `1790000000.2`).
- **same** — one frozen instant for both renders: byte-identical.
- **midday** — frozen at `MIDDAY_TS` for both renders: byte-identical,
  and the tap path works fine under the frozen clock (no
  time-dependent callback check: `_handle_callback` verifies the
  HMAC signature only, `telegram.py:8161+`).

Classification (slice-186 way): **(a) the test pins a wrong /
incomplete expectation** — two renders of live data at two
different instants cannot be byte-identical. Production is the
right side: a ticket detail *should* show live ages, and the
tap/typed parity the test guards is real. The fix is therefore in
the test, and it is not a loosening: the assertion stays
byte-exact, the comparison is just made on one frozen instant.

Why not a production seam: threading a `now` through
`board_rows` → `ticket_for` → `_mission_ticket` →
`mission_liveness` would make each *single* render internally
consistent, but the tap and the typed calls are two separate
commands — each would still capture its own `now` and differ.
Only a frozen clock makes the two sides read the same instant,
and the ratchet's own H39 grandfather comment
(`tests/test_no_direct_clock.py:171-188`) already records that
threading a `now` seam through `mission_liveness` "would be a
production API change in a hygiene lane for a non-regression
(H21 precedent)". The pinned reads involved, for the record:

- `missions/mission.py:111` — `mission_liveness` heartbeat age
  (pinned read; no `now` seam, by the H39 decision above).
- `nomorals/agents/run_ticket.py:1320` (`ticket_for`) and `:1477`
  (`ticket_coverage`) — `now = time.time() if now is None else now`.
- Neither is a forbidden anchor (`planning_p9.py:286`,
  `scheduler_section_b.py:288` — untouched, not in scope).

The no-heartbeat `heartbeat_age_s` rendering as ~1.79e9 s (epoch
fallback) is a production smell, but it is NOT the flake's cause
— `age_s` alone flips the assertion — so it is left as-is here,
not sprawled into this slice.

## Fix

`tests/test_board_button_taps.py` only (14 insertions, 2 deletions):

```python
from tests.frozen_clock import MIDDAY_TS  # noqa: E402

def test_open_tap_matches_typed(self) -> None:
    board = self._run("/runs")
    m_ord = self._ordinal(self._text(board), "board-keeper")
    # The ticket detail embeds live clock values — the
    # liveness line's age_s and heartbeat_age_s are both
    # round(now, 1) — so the tap render and the typed render
    # read the clock at different instants and differ whenever
    # a 0.1s rounding boundary falls between them. The
    # comparison is only meaningful on one frozen instant:
    # both renders read MIDDAY_TS (tests.frozen_clock), and
    # the byte-exact assertion stands. Production is
    # untouched — the ticket still shows live ages there.
    with mock.patch("time.time", return_value=MIDDAY_TS):
        tapped = self._tap(f"runs {m_ord}")
        typed = self._run(f"/runs {m_ord}")
    self.assertEqual(self._text(tapped[0]), self._text(typed))
```

`mock.patch("time.time", ...)` freezes the clock for both renders
(the `time` module object is shared, so both `run_ticket`'s and
`mission`'s reads see it); `time.monotonic()` is untouched, so
timeouts/deadlines still work. `MIDDAY_TS` is a constant, not a
clock read — the file still has exactly **1** direct
`time.time()` call (the setUp seed), so the clock ratchet needs no
re-pin (`tests/test_no_direct_clock.py` passes 2/2, and the file's
baseline pin of 1 is unchanged). No sleep, no retry, no assertion
weakened. The freeze covers only the two compared renders; the
board render before it stays on the real clock.

## Determinism proof (on the fixed test)

- **Forced clock skew** (`probe_fixed_skew.py`): a globally
  ADVANCING clock (+0.37 s per `time.time()` call) installed
  around the whole test, 5 iterations — **5/5 PASS**. The outer
  skew reaches setUp and the board render but cannot reach the
  comparison: the test's own freeze pins both renders.
- **Target alone, after:** 20 runs (`runs/alone_after_20.txt`) —
  **20/20 pass, 0 failed** (before: 7/20 failed).
- **No-abort baseline / settle path:** not applicable — no
  production code changed and the settle path is untouched, so
  the slices 188–193 settle rigs were not re-run; the board-file
  and social-organ runs below are the regression cover.

## Before / after

Before-runs were taken at this base by restoring the base blob of
the test file (`git checkout HEAD -- tests/test_board_button_taps.py`,
diff saved to `fix.patch` first, re-applied after — no stash).

### Target test alone

| | before | after |
|---|---|---|
| 20 alone runs | **7 failed / 13 passed** | **0 failed / 20 passed** |

### Own test file — `tests/test_board_button_taps.py` (41 tests)

| | before | after plain | after isolated |
|---|---|---|---|
| passed / failed / skipped | 27 / 14 / 0 | **27 / 14 / 0 — failure set identical** | **27 / 14 / 0 — failure set identical** |

The 14 are the pre-existing board failures from slice 165
(`board_before.xml` / `board_after.xml` / `board_after_iso.xml`;
`BOARD-FAILSET-IDENTICAL` by diff). The target test passes in all
three runs; it was not in the before failure set either (the flake
did not fire in that particular full-file run — consistent with a
~35% stochastic rate).

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after plain | after isolated |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 250 / 0 / 1 | **250 / 0 / 1 — identical** | **250 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same | same |

### Social organ tests (49 files, slice-165 definition)

Every test file importing `nomorals.social.profiles`,
`nomorals.social.voice_notes`, `nomorals.social.whatsapp_cost`,
`nomorals.social.drafts`, `nomorals.social.leads` or
`nomorals.social.voice` (re-enumerated at this base —
`social_files.txt`, identical to slice 165's list;
`test_mongo_p5.py` run separately as the seam lane below).

| | before | after plain | after isolated |
|---|---|---|---|
| collected | 1037 | 1037 | 1037 |
| passed / failed / skipped | 989 / 47 / 1 (+1 error) | **989 / 46 / 1 (+1 error)** | **989 / 46 / 1 (+1 error)** |
| failure set | 46 pre-existing + the flake (fired in this run) | **46 pre-existing, identical** (`SOCIAL-AFTER-FAILSET-IDENTICAL-TO-BEFORE-MINUS-FLAKE`) | **46 pre-existing, identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

The before failure set minus the flake is identical to slice
165's final failure set (`FAILSET-IDENTICAL-TO-S165`, 48 lines:
47 FAILED + 1 ERROR). The after plain run removes exactly one
failure — the flake — and nothing else moves.

### Social seam lane — `test_mongo_p5.py`

| | before | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

## Ruff on the touched file

Base blob vs after, same file (`tests/test_board_button_taps.py`):

- Base blob: **0 errors** (`ruff check` clean).
- After: **0 errors** — clean. One iteration: the first version
  of the added import tripped **I001** (import block unsorted —
  `tests.frozen_clock` after `test_artifact_command` with no blank
  line); fixed by the blank line ruff's own suggestion prescribes.
  No finding touches any changed line.

## Clock ratchet

`tests/test_no_direct_clock.py`: **2/2 pass** after. The file's
direct-clock-read count is unchanged at **1** (the setUp seed);
`MIDDAY_TS` and the `mock.patch("time.time", ...)` string add no
read, so no re-pin was needed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s201/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s201/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s201/tmp`.

- Exit code: **0**, single attempt, ~285 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 62.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–200. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s201/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (slice 200's final snapshot as the
baseline) and after. The plain pytest runs leaked 12 test files
into the real home — `~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` (failure telemetry, same site
as slices 195/196/198–200) and ten generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 12 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s201/realhome_leaked/`. Final diff
vs the slice-200 baseline: nothing — the real home is exactly as
it was. (The `claims.db-shm` / `claims.db-wal` sidecars flicker
with SQLite checkpointing; they are transient, not deletions.)

## Census

No regen: this slice adds/removes no `.py` file and no test, so no
count moved. `tests/test_stale_numbers.py` was not re-run (nothing
to go stale).

## Runtime-restart note

The first isolated social-organ after-run was killed by a runtime
restart ~15 min in (~70% through, no junitxml). Per the slice-165
precedent the WHOLE verification was re-run from scratch with
fresh isolated homes (`iso_home2` / `iso_nmhome2`) — no partial
run is reported as complete. The re-run finished cleanly in
~18.9 min: 1037 tests, 989 passed / 46 failed / 1 error /
1 skipped, failure set identical to the plain after-run.

## Leftovers

- The 46 pre-existing social-organ failures (button/board/UI
  tests, unrelated to home paths or to this flake) remain; none
  was introduced or fixed here — each is its own later slice.
- The no-heartbeat `heartbeat_age_s` rendering as the raw epoch
  (~1.79e9 s) is a production smell worth a look on its own
  slice: a mission with no heartbeat should arguably report the
  field absent instead of a 57-year age. It is not this slice's
  defect and changing it would not have fixed the flake (`age_s`
  flips it alone).
- The other two `test_open_tap_matches_typed` tests in the same
  file (Calendar `:331`, Cases `:501`) compare renders with no
  live-clock field on their lines; they pass as-is and were not
  touched.

## Files changed

- `tests/test_board_button_taps.py` — the fix (frozen clock around
  the two compared renders + the `MIDDAY_TS` import).
- `docs/CAPS_SWEEP_SLICE201.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s201/` —
  `probe_diff.py` + `probe_skew.py` + `probe_fixed_skew.py`
  (diagnosis + deterministic rigs), `fix.patch` (the saved diff),
  `board_base.py` (base blob for the ruff comparison),
  `social_files.txt` / `social_files_nmongo.txt` (organ file list),
  `runs/` (`alone_base_20.txt` 7/20 fail, `alone_after_20.txt`
  20/20 pass, `fail_capture_1.txt`, `board_before/after/after_iso`
  `.txt/.xml`, `neighbours9_before/after/after_iso` `.txt/.xml`,
  `social_before/after/after_iso2` `.txt/.xml` (the first
  `social_after_iso` files are the killed partial run — ~70%,
  no junitxml — superseded by the clean `iso2` re-run),
  `mongo_after.txt/.xml`, `social_before_failset.txt` /
  `social_after_failset.txt`), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home/` + `iso_nmhome/` + `iso_home2/` + `iso_nmhome2/`
  (isolated pytest homes), `nm_home_doctor/` + `doctor_home/`
  (isolated doctor homes), `realhome_now.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home
  snapshots) + `realhome_leaked/` (the 12 moved files), `tmp/`
  (pytest TMPDIR).
