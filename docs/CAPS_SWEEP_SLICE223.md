# Caps sweep — slice 223: grant the measurement-spine rig the capabilities production passes

## What this slice did

Closes the one `TestJobEndToEnd` single slice 221 recorded in
`tests/test_ws3p1_measurement_spine.py`
(`test_tool_registered_and_directly_callable`). The rig called
`ToolRegistry.call` with no capabilities, so the policy denied
the tool's `net.out` effect — the same shape as slice 208's
cluster F. The rig now calls the tool with the scheduler's own
grant — `Scheduler(ctx).grant_for_tool(tool)` — exactly the way
production scheduled calls do. No production code touched, no
test deleted, no assertion loosened, no capability granted beyond
what the tool declares. No other queue item touched.

This test is NOT in the 49-file social organ set, so the social
counts do not move in this slice — the social verification below
is the unchanged-expectation check (1034 / 2 / 1 (+1 error)).

Worktree `~/workspace/nomorals-2.0-gc-s223`, base `c05663be`
(slice 222 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s223/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before any edit)

`ToolRegistry.call` defaults to `actor="system"` with no
capabilities (`nomorals/tools/registry.py:5282-5294`); with
`capabilities=None` the registry's default-grant mode `"context"`
looks for a grant on the context and the rig's bare
`SimpleNamespace` context carries none, so the grant is
`CapabilitySet.none()` and the policy denies the effects.
Production scheduled callers pass
`capabilities=self.grant_for_tool(tool)`
(`nomorals/agents/scheduler.py:5701`); `grant_for_tool`
(`scheduler.py:1603-1640`, minimal mode, the default) looks the
tool's declared capability up live in the registry and returns
exactly `CapabilitySet.of(cap)` — never `all()`. The test rig
(`tests/test_ws3p1_measurement_spine.py:212`) passed none, so
the policy denied the `net.out` effect. The policy was doing its
job on an ungranted actor; this is not a production bug.

Probe (`probe_grant.py`, before the fix) confirmed the mechanism
and the exact grant, building a real `Scheduler` on the rig's
own context:

```
spec.capability = net.out
tool_grant_mode = minimal
grant = CapabilitySet(patterns=frozenset({'net.out'}))
```

Declared capability verified at its registration:
`social_metrics_refresh` `capability=Capability.NET_OUT`
(`nomorals/tools/social.py:1196`).

Reproduced alone on base: the test fails with the exact
policy-denied symptom —

```
AssertionError: Err(policy.denied: actor 'system' lacks 'net.out')
```

## Fix

Test-only, one file, 26 insertions / 2 deletions.

`tests/test_ws3p1_measurement_spine.py`:

- New helper `_call_with_scheduler_grant(ctx, registry, tool,
  **kwargs)` (:151-170): calls `registry.call` with
  `capabilities=Scheduler(ctx).grant_for_tool(tool)` — the
  scheduler itself, on the rig's own context, so the grant is
  production's minimal grant by construction, looked up live per
  tool. No capability is granted that the tool did not declare;
  the policy still gates the call (a tool needing more than its
  declared capability would still be denied).
- The one call site (:235-236) goes through it; the `_ctx`
  binding becomes `ctx` so the context is passed to the helper.
  No other `registry.call` exists in the file — the helper is
  used by exactly this one test, so no other test's behaviour
  can change through it. The sibling test in the same class,
  `test_scheduled_job_runs_the_spine`, already runs through
  `Scheduler.run_now` (the production path with its own grant)
  and is untouched.

Not granted: `CapabilitySet.all()`, no policy disable, no
registry bypass.

## Before / after

### Target test alone

| | before | after (3×) | negative control (base rig restored) |
|---|---|---|---|
| result | **fail** — `Err(policy.denied: actor 'system' lacks 'net.out')` | **pass in all 3 runs** | **fail** — identical policy-denied symptom |

Negative control: the fixed test file was copied to scratch, the
base blob restored over the worktree copy via
`git show c05663be:tests/test_ws3p1_measurement_spine.py` (no
stash), the test re-run (fails again with the identical
policy-denied symptom), then the fixed file restored from the
scratch copy (`diff -q` clean, `git diff --stat` back to the one
intended file). The rig change is what flips the test.

### Touched file in full — `tests/test_ws3p1_measurement_spine.py` (18 tests)

| | before (base) | after |
|---|---|---|
| passed / failed | 17 / 1 | **18 / 0** |

The 1 before-failure that moves is the slice's test; no
neighbour in the file moves.

### Social organ tests (49 files, slice-165 definition)

| | slice 222 after (plain) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1034 / 2 / 1 (+1 error) | **1034 / 2 / 1 (+1 error)** | **1034 / 2 / 1 (+1 error)** |
| failure set | 2 + 1 error | **identical to slice 222's after-set** | **identical to plain after** |

Plain: 1480 s (~24m40s), single attempt. Isolated: 1468 s
(~24m28s), single attempt. No run was killed by a restart.

The failure-set diff against slice 222's plain after-set is empty
— nothing moves in either direction, as expected: the fixed test
is not in the organ set.

Remaining failures in the set (2 + 1 error):

- G ×2 — `cryptography` missing in this cell
  (`test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`).
- The 1 error — `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral`
  (`NM_TEST_TMPDIR` unset).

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
| skip | `test_9_boomplay_search_live` (http_403) | same test (`site_error` — same skip, transient reason) |

Plain: 221 s (~3m41s), single attempt. Isolated: 290 s
(~4m50s), single attempt.

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_ws3p1_measurement_spine.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix passes a capability
grant, not a clock — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-pinned. Its state is exactly its base
state: it fails only on the pre-existing drift —
`tests/test_games_economy_branch.py: 11 direct clock reads,
above baseline 9` — slice 212's note, out of scope for this
slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s223/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s223/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s223/tmp`.

- Exit code: **0**, single attempt, ~297 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head line:
  `NoMorals Core 0.1.0 profile=workstation`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock
  provider; native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–222. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s223/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 7 test files into the real home — the failure telemetry
`~/.nomorals/failures/agents.partner.json` and
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav` (same shape
as slices 218–222). Per the slice-57 lesson, all 7 were moved
(not deleted) to `~/workspace/cap-sweep-scratch/s223/realhome_leaked/`.
Final diff vs the before snapshot: nothing — the real home is
exactly as it was. (No `claims.db-shm` / `claims.db-wal`
sidecars appeared in the file diff this time.)

## Census

Regen was required: the fix adds net +17 non-blank,
non-comment lines to the test file (the helper plus its
docstring), so `tests/test_stale_numbers.py` failed at the
first after-check on `test_test_and_line_counts_in_docs`
(`'2,263,754 non-blank' not found`, README still pinned
2,263,737). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`: total lines
2,263,737 → **2,263,754** (+17), lines in `nomorals/` 1,472,361
unchanged. Test functions 53,322, test files 2,561, total files
5,868, `nomorals/` files 3,280 — all unchanged. README.md
updated in 3 spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice223`, same date 2026-12-20) in
the same commit; no `.py` file was added or removed between the
final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after.

## Leftovers

The `TestJobEndToEnd` test is now closed. The remaining
social-organ failures: **2 failures + 1 error** (G ×2 and the
`NM_TEST_TMPDIR` error — see the social table above).

Adjacent defects recorded by earlier slices, not fixed here:

- Slice 222's stale `CAPTION` constant
  (`tests/test_gapfix_music_engine_v2.py:30-38`) — plain-ASCII
  header, fullwidth title, plain artist — against the real
  render (double-struck header, script title/artist). Its tests
  pass by construction (they hand the constant to the adapter and
  assert it comes back unchanged), so it is not a failure;
  re-pinning it to the real render is a later slice's call.
- Slice 211's Baileys burst-guard shared durable state
  (`data/chat/outbox` shares one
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

- `tests/test_ws3p1_measurement_spine.py` — the new
  `_call_with_scheduler_grant` helper (Scheduler's own
  `grant_for_tool`, minimal mode) and the one
  `TestJobEndToEnd` call site routed through it (26 insertions /
  2 deletions).
- `README.md` — census re-pin, 3 spots (2,263,754 lines;
  branch slice223).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice223).
- `docs/CAPS_SWEEP_SLICE223.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s223/` —
  `probe_grant.py` (grant-mechanism probe),
  `test_ws3p1_measurement_spine_fixed.py` (negative-control
  restore source), `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_social.sh` /
  `run_n9.sh` (repeat runners), `runs/` (target before ×1 /
  after ×3 / negctrl + file before/after + social plain +
  isolated + neighbours plain + isolated + stale after-fix /
  after-regen + ratchet after `.txt/.xml`,
  `*_failset.txt` files), `ruff/` (base blob + base/after
  outputs), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_after_iso/` + `iso_nmhome_after_iso/` +
  `iso_home_n9_after_plain/after_iso/` +
  `iso_nmhome_n9_after_plain/after_iso/` (isolated pytest
  homes), `nm_home_doctor/` + `doctor_home/` (isolated doctor
  homes), `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files), `regen_after.txt`
  (census regen output), `tmp/` (pytest TMPDIR).
