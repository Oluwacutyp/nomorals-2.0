# Caps sweep — slice 202: no-heartbeat `heartbeat_age_s` renders `None`, not the epoch

## What this slice did

Closes the production smell slice 201 left open: a mission that never
heartbeated rendered `heartbeat_age_s` as the epoch itself (~1.79e9 s)
on the ticket liveness line, because `mission_liveness` fell back
`hb.at` to `0.0` and aged from there. The struct now carries
`heartbeat_age_s: None` when no heartbeat was ever recorded, and
every consumer renders that honestly — the ticket line omits the
field, the steward's prose reads "never", reconcile reads "unknown"
via the existing `fmt_duration(None)` convention, and the health
entry carries `None` beside its already-`None`
`checkpoint_age_seconds`. A heartbeated mission renders exactly as
before (same numbers, same rounding). No other queue item touched;
the 46 pre-existing social-organ failures and the 14 pre-existing
board failures are untouched (failure sets identical before/after,
see below).

Worktree `~/workspace/nomorals-2.0-gc-s202`, base `92e362ff`
(slice 201 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s202/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## Census (producers + consumers)

The single producer is `mission_liveness`
(`nomorals/missions/mission.py:99-119`): `hb.at` fell back to
`0.0`, so `round(time.time() - 0.0, 1)` was the epoch. Every
consumer was read before choosing the shape:

| Consumer | Use of the age | What `None` needs there |
|---|---|---|
| `MissionStore.reconcile` (`mission.py:1162-1171`) | `alive` verdict + `fmt_duration(age)` in the "runner died" reason | Nothing: `fmt_duration(None)` already returns `"unknown"` (its documented `None` case). Reason becomes "no heartbeat for unknown (no heartbeat ever recorded)". |
| `_mission_ticket` (`agents/run_ticket.py:491-499`) | renders the liveness dict via `ticket_board._fmt` | Nothing: `_fmt` drops `None` dict entries, so the line omits the field. |
| `MissionRunner.health` (`missions/runner.py:2032-2033`) | `hb_age <= threshold` arithmetic | Guard: `hb_age is not None and hb_age <= threshold` — the exact guard the `cp_fresh` line below it already uses. |
| `MissionsAdapter.discover` (`agents/outcome_steward.py:256-266`) | `heartbeat_age_s` in the orphaned case's detail dict | Omit the key when `None`: `_detail_facts` renders each value verbatim with `str()`, so a `None` would print as "None". |
| `MissionsAdapter.collect` (`agents/outcome_steward.py:329-335`) | prose `f"heartbeat age {age}s"` | Render `"never"` when `None`, else `f"{age}s"`. |
| `MissionRunner.self_heal` (`runner.py:2077`), `self_improvement.py:207` | `alive` only | Nothing. |
| `healing_ticket.py` liveness fills | own fields, no `mission_liveness` | Nothing. |

No test pinned the epoch-age value literally (grep over `tests/`
finds only comments); the slice-201 test compares tap vs typed
renders byte-exactly with no literal pin, so it needed no re-pin —
both renders now omit the field and stay byte-identical.

## The codebase's "never happened" convention (evidence, not invention)

`None` is what this codebase already means by "no such event":

- `run_ticket._age(now, ts)` (`run_ticket.py:286-293`) returns
  `None` for a missing/zero timestamp — and the sibling job ticket
  (`run_ticket.py:600-609`) already renders a missing heartbeat
  exactly this way: `_age(now, snap.get("last_heartbeat_at"))` →
  `None` → `_fmt` drops the field from the line. The mission ticket
  now matches its own sibling.
- `runner.health()` already returns `checkpoint_age_seconds: None`
  when never checkpointed (its own docstring says so); the
  heartbeat age now sits beside it as `None` when never
  heartbeated, with the same `is not None` freshness guard.
- `fmt_duration(None)` returns `"unknown"` (its documented case).

So the fix is `None` in the struct + the renderers' existing
`None` handling — no new convention, no new rendering word except
the steward's prose "never" (a sentence cannot omit a word the way
a dict line omits a field).

## The failure (at base, reproduced)

Frozen clock (`MIDDAY_TS`), a mission with no heartbeat
(`probe_base.py`):

```
1. mission_liveness (no heartbeat): {'alive': False, 'heartbeat_age_s': 1791979200.0, 'process_alive': False}
   mission_liveness (heartbeat 10s ago): {'alive': True, 'heartbeat_age_s': 10.0, 'process_alive': False}
   mission_liveness (heartbeat 90s ago): {'alive': True, 'heartbeat_age_s': 90.0, 'process_alive': False}
2. ticket liveness dict: {..., 'age_s': 0.0, 'alive': False, 'heartbeat_age_s': 1791979200.0, 'process_alive': False}
   rendered liveness line: status: running; created_at: 2026-12-20 00:36; updated_at: 2026-10-14 12:00; age_s: 0.0; alive: no; heartbeat_age_s: 1791979200.0; process_alive: no
3. runner.health() entry: {..., 'checkpoint_age_seconds': None, 'heartbeat_age_seconds': 1791979200.0, 'stuck': True, 'stall': None}
4. steward collect() liveness summary: runner alive=False; heartbeat age 1791979200.0s; process alive=False (liveness is context, never an outcome)
```

`1791979200.0` is exactly `MIDDAY_TS` — the frozen "now" minus
the `0.0` fallback. On the live clock (slice 201's capture) it was
`1797721233.4`. The reconcile reason on base is the same smell in
prose: "runner died — no heartbeat for 499368h 39m (no heartbeat
ever recorded)" — a 57-year age (captured by the base-failure run
of the g3 pin below).

## Fix

Production, three files, no-heartbeat path only:

- `nomorals/missions/mission.py` — `mission_liveness`: parse `hb.at`
  with `float(hb.get("at"))`; missing / zero / negative / malformed
  → `age = None` (the verdict still treats the age as infinite —
  `age is not None and age <= limit` — so a never-heartbeated worker
  is never alive on age). `heartbeat_age_s` is `None` when the age
  is `None`, else `round(age, 1)` exactly as before. Docstring
  records the `None` case.
- `nomorals/missions/runner.py` — `health()`: `hb_fresh =
  hb_age is not None and hb_age <= threshold` (the `cp_fresh`
  guard, one line below); docstring notes `heartbeat_age_seconds`
  is `None` when never heartbeated.
- `nomorals/agents/outcome_steward.py` — `discover`: the orphaned
  case's detail omits `heartbeat_age_s` when it is `None` (comment
  cites the verbatim `_detail_facts` render); `collect`: the prose
  reads `heartbeat age never` when `None`, else `f"{age}s"`.

`reconcile` needed no change (`fmt_duration(None)` → `"unknown"`).

Pin tests, written first and proven to fail on base (7 tests):

- `tests/test_missions_wiring.py::MissionLivenessTests` (new class,
  frozen clock via `mock.patch("time.time", ...)` + `MIDDAY_TS` —
  a string + a constant, no direct clock read, ratchet baseline
  unchanged at 4): no-heartbeat age is `None` (+ `alive`/`process_alive`
  False); heartbeated 10 s / 90 s ago renders `10.0` / `90.0`
  (control — passes on base too); zero/negative/malformed `at`
  reads `None`; `health()` entry carries `heartbeat_age_seconds:
  None` and the mission still counts as stuck.
- `tests/test_d18p2_run_ticket.py::MissionTicketTests::test_mission_without_heartbeat_omits_heartbeat_age`:
  ticket liveness `heartbeat_age_s is None` and the `_fmt`-rendered
  line contains no `heartbeat_age_s`.
- `tests/test_d15p4_outcome_steward.py::DiscoveryTests::test_orphaned_case_without_heartbeat_reports_never`:
  `collect()` liveness summary contains "heartbeat age never".
- `tests/test_missions_g3.py::ReconcileTests::test_missing_heartbeat_ever_also_flips`:
  + `assertIn("no heartbeat for unknown", rec["reason"])` on the
  existing no-heartbeat reconcile test.

Base failure (6 of the 7 fail; the heartbeated control passes):

```
FAILED ...MissionLivenessTests::test_no_heartbeat_age_is_none
  AssertionError: 1791979200.0 is not None
FAILED ...MissionLivenessTests::test_no_heartbeat_health_entry_age_is_none_and_stuck
  AssertionError: 1797727087.8 is not None
FAILED ...MissionLivenessTests::test_zero_or_malformed_heartbeat_age_is_none
  AssertionError: 1791979200.0 is not None : at=0
FAILED ...MissionTicketTests::test_mission_without_heartbeat_omits_heartbeat_age
  AssertionError: 1797727089.5 is not None
FAILED ...DiscoveryTests::test_orphaned_case_without_heartbeat_reports_never
  AssertionError: 'heartbeat age never' not found in 'runner alive=False; heartbeat age 1797727090.2s; ...'
FAILED ...ReconcileTests::test_missing_heartbeat_ever_also_flips
  AssertionError: 'no heartbeat for unknown' not found in 'runner died — no heartbeat for 499368h 39m (no heartbeat ever recorded)'
```

## After the fix (probe, same frozen clock)

```
1. mission_liveness (no heartbeat): {'alive': False, 'heartbeat_age_s': None, 'process_alive': False}
   mission_liveness (heartbeat 10s ago): {'alive': True, 'heartbeat_age_s': 10.0, 'process_alive': False}
   mission_liveness (heartbeat 90s ago): {'alive': True, 'heartbeat_age_s': 90.0, 'process_alive': False}
2. ticket liveness dict: {..., 'age_s': 0.0, 'alive': False, 'heartbeat_age_s': None, 'process_alive': False}
   rendered liveness line: status: running; created_at: 2026-12-20 00:38; updated_at: 2026-10-14 12:00; age_s: 0.0; alive: no; process_alive: no
3. runner.health() entry: {..., 'checkpoint_age_seconds': None, 'heartbeat_age_seconds': None, 'stuck': True, 'stall': None}
4. steward collect() liveness summary: runner alive=False; heartbeat age never; process alive=False (liveness is context, never an outcome)
```

Heartbeated rigs render identically before/after (10.0, 90.0 —
same numbers, same rounding). All 7 pin tests pass after.

## Before / after

Before-runs were taken at this base by restoring the base blobs
of the three production files (`git checkout HEAD -- <files>`,
fixed copies saved to scratch first, restored after — no stash).

### Own files — `test_missions_wiring.py`, `test_d18p2_run_ticket.py`, `test_d15p4_outcome_steward.py`, `test_missions_g3.py`, `test_board_button_taps.py`, `test_no_direct_clock.py` (153 tests)

| | before plain | after plain | after plain (2nd) | after isolated |
|---|---|---|---|---|
| passed / failed / skipped | 133 / 20 / 0 | **139 / 14 / 0** | **139 / 14 / 0** | **139 / 14 / 0** |

The 20 before-failures are the 14 pre-existing board failures
(slice 165's set, unchanged since slice 201) + the 6 pin failures.
The after failure set is exactly the before set minus the 6 pins
(`OWN-AFTER-FAILSET = OWN-BEFORE-FAILSET minus pins`,
`OWN-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`,
`OWN-AFTER2-FAILSET-IDENTICAL-TO-AFTER`).

Service-restart note: the first attempt of the second plain
after-run was killed by a service restart mid-flight (43-byte
partial log, no junitxml). Per the guard it was retried once; the
retry completed cleanly and is the run reported above. Both
attempts are reported here honestly; no partial run is reported
as complete.

### Slice-201 target test alone

`tests/test_board_button_taps.py::RunsTapTests::test_open_tap_matches_typed`
20 runs after: **20/20 pass**. The frozen-clock comparison still
holds — both renders now omit `heartbeat_age_s` and stay
byte-identical — and the test needed no re-pin (it pins no
literal).

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before plain | after plain | after isolated |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 250 / 0 / 1 | **250 / 0 / 1 — identical** | **250 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same | same |

### Social organ tests (49 files, slice-165 definition)

Re-enumerated at this base (`social_files.txt`): the plain grep
now also matches `tests/test_lazy_constants_guard.py`, which only
mentions the social module paths as strings and imports none of
them — it is not part of the organ definition, so the list used is
slice 201's exact 50-file list (49 + `test_mongo_p5.py` run
separately as the seam lane below).

| | before plain | after plain | after isolated |
|---|---|---|---|
| collected | 1037 | 1037 | 1037 |
| passed / failed / skipped | 989 / 46 / 1 (+1 error) | **989 / 46 / 1 (+1 error)** | **989 / 46 / 1 (+1 error)** |
| failure set | 46 pre-existing + 1 error | **identical** (`SOCIAL-FAILSET-IDENTICAL`) | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

The before set is slice 201's after set (the slice-201 flake is
already fixed at this base, so it does not fire in the before
run — 46, not 47).

### Social seam lane — `test_mongo_p5.py`

| | before | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

## Ruff on the touched files

Base blob vs after, per file:

| file | base | after |
|---|---|---|
| `nomorals/missions/mission.py` | 8 fixable | **8 fixable — same set** |
| `nomorals/missions/runner.py` | 4 fixable | **4 fixable — same set** |
| `nomorals/agents/outcome_steward.py` | clean | **clean** |
| `tests/test_missions_wiring.py` | 1 fixable (pre-existing SIM117) | **1 fixable — same one** |
| `tests/test_d18p2_run_ticket.py` | clean | **clean** |
| `tests/test_d15p4_outcome_steward.py` | clean | **clean** |
| `tests/test_missions_g3.py` | 1 fixable | **1 fixable — same set** |

One iteration: my first version of the `MIDDAY_TS` import in
`test_missions_wiring.py` carried a comment between the import
lines, which tripped **I001** (import block unsorted); fixed by
moving the note into the new test class's docstring, where it
already lived. No finding touches any changed line.

## Clock ratchet

`tests/test_no_direct_clock.py`: **2/2 pass** in every own-files
run. The new pin tests use `mock.patch("time.time", ...)` (a
string, not a read) and the `MIDDAY_TS` constant, so the file
baselines are unchanged (`test_missions_wiring.py`: 4,
`test_d18p2_run_ticket.py`: 3) and no re-pin was needed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s202/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s202/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s202/tmp`.

- Exit code: **0**, single attempt, ~3m57s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 62.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–201. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s202/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

One trap-adjacent lesson, recorded for later slices: pytest
resolves `~` in a `--junitxml=~/...` path against the *redirected*
`HOME`, so the first isolated own-files run's xml landed under
`iso_home/workspace/...` instead of `runs/` — recovered by copying
it out; later isolated runs used absolute paths.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked the same 12 test files into the real home as slices
195/196/198–201 — `~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` (failure telemetry) and ten
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 12 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s202/realhome_leaked/`. Final diff
vs the before snapshot: nothing but the transient
`claims.db-shm` / `claims.db-wal` sidecars flickering with SQLite
checkpointing (present in the before snapshot, absent after —
transient, not deletions). The real home is otherwise exactly as
it was.

## Census

No regen: this slice adds/removes no `.py` file and no test
count moves — 7 pin tests added to existing files, no file
added or removed — so no count moved. `tests/test_stale_numbers.py`
was not re-run (nothing to go stale).

## Leftovers

- The 46 pre-existing social-organ failures and the 14
  pre-existing board failures remain; none was introduced or
  fixed here — each is its own later slice.
- `reconcile`'s never-heartbeated reason now reads "no heartbeat
  for unknown (no heartbeat ever recorded)" — honest via
  `fmt_duration(None)`, but "unknown" beside the explicit
  "(no heartbeat ever recorded)" is mildly redundant. Left as-is:
  changing the reason's wording would be a second rendering
  decision, not this slice's defect.

## Files changed

- `nomorals/missions/mission.py` — `mission_liveness` returns
  `heartbeat_age_s: None` when no heartbeat was ever recorded.
- `nomorals/missions/runner.py` — `health()` guards the `None`
  age (never fresh, never compared); docstring notes the `None`.
- `nomorals/agents/outcome_steward.py` — `discover` omits the age
  key when `None`; `collect` prose reads "never".
- `tests/test_missions_wiring.py` — `MissionLivenessTests` (4 pin
  tests: struct, heartbeated control, zero/malformed, health entry).
- `tests/test_d18p2_run_ticket.py` — ticket render pin (age `None`,
  line omits the field).
- `tests/test_d15p4_outcome_steward.py` — steward prose pin
  ("heartbeat age never").
- `tests/test_missions_g3.py` — reconcile reason pin ("no
  heartbeat for unknown").
- `docs/CAPS_SWEEP_SLICE202.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s202/` —
  `probe_base.py` + `probe_base_out.txt` / `probe_after_out.txt`
  (reproduction + after rigs), `mission_fixed.py` /
  `runner_fixed.py` / `steward_fixed.py` (fixed production copies
  used across the before/after blob swaps), `pin_tests_base_fail.txt`
  / `pin_tests_base_fail_all.txt` / `pin_tests_after.txt`
  (pin-test base/after runs), `failset.py` (junitxml failure-set
  extractor), `social_files.txt` / `social_files_nmongo.txt`
  (organ file list), `runs/` (`own_before/after/after_iso/after2`
  `.txt/.xml`, `s201_target_20x.txt`, `neighbours9_before/after/
  after_iso` `.txt/.xml`, `social_before/after/after_iso` `.txt/.xml`,
  `mongo_before/after` `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blobs + `ruff_compare.txt`), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` + `iso_home2/` +
  `iso_nmhome2/` (isolated pytest homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes), `realhome_before.txt` /
  `realhome_after.txt` / `realhome_final.txt` (real-home snapshots)
  + `realhome_leaked/` (the 12 moved files), `tmp/` (pytest TMPDIR).
