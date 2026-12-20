# Caps sweep — slice 208: grant the mediaorgans test rig the capabilities production passes

## What this slice did

Fixed cluster F from slice 206's triage (the 3 mediaorgans tool-call
failures — a test-rig setup gap, not a production bug): the rig called
`ToolRegistry.call` with no capabilities, so the policy denied the
write/net effects. The rig now calls each tool with the scheduler's
own grant — `Scheduler.grant_for_tool(tool)` — exactly the way
production scheduled calls do. No production code touched, no test
deleted, no assertion loosened, no capability granted beyond what
each tool declares. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s208`, base `f57314b4`
(slice 207 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s208/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

`ToolRegistry.call` defaults to `actor="system"` with no
capabilities (`nomorals/tools/registry.py:5282-5294`); with
`capabilities=None` the registry's default-grant mode `"context"`
looks for a grant on the context (`_call_inner`,
`registry.py:4539-4555`) and the rig's bare `SimpleNamespace`
context carries none, so the grant is `CapabilitySet.none()` and
the policy denies the effects. Production scheduled callers pass
`capabilities=self.grant_for_tool(tool)`
(`nomorals/agents/scheduler.py:5701`); `grant_for_tool`
(`scheduler.py:1603-1640`, minimal mode, the default) looks the
tool's declared capability up live in the registry and returns
exactly `CapabilitySet.of(cap)` — never `all()`. The test rig
(`tests/test_mediaorgans_wiring.py::_registry`) passed none, so
the policy denied the write/net effects. The policy was doing its
job on an ungranted actor; this is not a production bug.

Probe (`probe_grant.py`, before the fix) confirmed the mechanism
and the exact grants, building a real `Scheduler` on the rig's
own context:

```
global_rhythm   spec.capability= fs.write   grant= CapabilitySet({'fs.write'})
musicgen_chain  spec.capability= fs.write   grant= CapabilitySet({'fs.write'})
weekly_content  spec.capability= net.out    grant= CapabilitySet({'net.out'})
Scheduler constructed ok, tool_grant_mode= minimal
```

Declared capabilities verified at their registrations:
`global_rhythm` `capability=Capability.FS_WRITE`
(`nomorals/media/global_rhythm.py:477`),
`musicgen_chain` `capability=Capability.FS_WRITE`
(`nomorals/media/musicgen_chain.py:838`),
`weekly_content` `capability=Capability.NET_OUT`
(`nomorals/tools/social.py:1121`).

## Fix

Test-only, one file, 31 insertions / 9 deletions.

`tests/test_mediaorgans_wiring.py`:

- New helper `_call_with_scheduler_grant(ctx, registry, tool,
  **kwargs)` (:63-78): calls `registry.call` with
  `capabilities=Scheduler(ctx).grant_for_tool(tool)` — the
  scheduler itself, on the rig's own context, so the grant is
  production's minimal grant by construction, looked up live per
  tool. No capability is granted that the tool did not declare;
  the policy still gates the call (a tool needing more than its
  declared capability would still be denied).
- The three cluster-F call sites (:97, :112, :219) go through it;
  the `_ctx` bindings become `ctx` so the context is passed to
  the helper. No other `registry.call` exists in the file — the
  helper is used by exactly these three tests, so no other test's
  behaviour can change through it. The fourth call path in the
  file, `test_job_runs_pipeline_end_to_end`, already runs through
  `Scheduler.run_now` (the production path with its own grant)
  and is untouched.

Not granted: `CapabilitySet.all()`, no policy disable, no
registry bypass. S3 (`test_ensure_registers_the_job_idempotently`,
exact-dict stale pin) is untouched, as instructed — it is a
different root cause and stays a leftover.

## Before / after

### Cluster tests alone (3 tests)

| | before | after | negative control (base rig restored) |
|---|---|---|---|
| passed / failed | 0 / 3 | **3 / 3** | **0 / 3** |

The before failures are the base run's own assertions, each with
the exact policy-denied symptom:

- F1 `test_global_rhythm_tool_generates_drums`:
  `Err(policy.denied: actor 'system' lacks 'fs.write')`
- F2 `test_musicgen_chain_tool_runs_the_chain`:
  `Err(policy.denied: actor 'system' lacks 'fs.write')`
- F3 `test_tool_direct_call`:
  `Err(policy.denied: actor 'system' lacks 'net.out')`

Negative control: the fixed test file was copied to scratch, the
base blob restored over the worktree copy via
`git show f57314b4:tests/test_mediaorgans_wiring.py` (no stash),
the 3 tests re-run (all 3 fail again with the identical
policy-denied symptoms), then the fixed file restored from the
scratch copy (`diff -q` clean, `git diff --stat` back to the one
intended file). The rig change is what flips the 3.

### Touched file in full — `tests/test_mediaorgans_wiring.py` (30 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 26 / 4 / 0 | **29 / 1 / 0** |

The 1 remaining failure is S3 (`test_ensure_registers_the_job_idempotently`,
the exact-dict stale pin) — untouched by design, still failing
exactly as at base.

### Social organ tests (49 files, slice-165 definition)

| | slice 207 after | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1017 / 19 / 1 (+1 error) | **1020 / 16 / 1 (+1 error)** | **1020 / 16 / 1 (+1 error)** |
| failure set | 19 + 1 error | **s207-after minus exactly the 3 cluster tests** | **identical to plain after** (`SOCIAL-ISO-FAILSET-IDENTICAL-TO-PLAIN-AFTER`) |

The diff of the failure set against slice 207's
`social_after_failset` is exactly the 3 cluster-F lines — no
other test moved in either direction. The presentation
ticket-render timing flake slice 206 recorded did NOT fire in
either run.

Plain run: ~23 min, single attempt, completed cleanly.
Isolated run: ~24 min, single attempt, completed cleanly.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (site_error) | same test (`http_403` — same skip, transient reason) |

## Ruff on the touched file

Base blob vs after (base read via `--stdin-filename` so the
test-file import rules apply):

| file | base | after |
|---|---|---|
| `tests/test_mediaorgans_wiring.py` | clean | **clean** |

## Clock ratchet

No clock reads added or removed — the fix passes a capability
grant, not a clock — so `tests/test_no_direct_clock.py` needs
no re-pin and was not re-run as a gate; the full social runs
above are the regression cover.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s208/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s208/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s208/tmp`.

- Exit code: **0**, single attempt, ~235 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–207. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s208/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work and after. The plain pytest runs
leaked 8 test files into the real home — the usual failure
telemetry `~/.nomorals/failures/agents.partner.json`,
`~/.nomorals/failures/media.contentops.json`,
`~/.nomorals/failures/museum.json` and five generated voice
intros `~/.nomorals/social/voice_intros/prof_*.wav`. Per the
slice-57 lesson, all 8 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s208/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

No regen: this slice adds/removes no `.py` file and no test —
3 tests re-pointed at the scheduler's grant in place — so no
count moved. `tests/test_stale_numbers.py` was not re-run
(nothing to go stale).

## Leftovers

The remaining social-organ failures, by slice 207's leftover
table minus cluster F (fixed here): **16 failures + 1 error**.

| Cluster | Size | Tests |
|---|---|---|
| C (stale fake `publish()` — the other fake) | 1 | `test_ws3p6_content_cell.py::test_scheduled_fire_posts_through_the_wired_poster` (C2) |
| D (`schedule_post` durable-scheduler shim) | 2 | `test_social_content_pipeline_failures.py::test_518_schedule_post_failure_keeps_queue_schedule`, `test_ws3p6_content_cell.py::test_schedule_post_refuses_a_scheduler_without_schedule_once` |
| E (adaptive `_with_home` Home row) | 2 | `test_gapfix_dynamic_buttons.py::TestPulseButtons::test_each_listed_proposal_gets_its_decision_row`, `TestGridPacking::test_failed_scheduled_strip_packs_two_per_row` |
| G (`cryptography` missing in this cell) | 2 | `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`, `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip` |
| H (LinkedIn unwired, isolation-order) | 1 | `test_ws3p3_platform_truth.py::test_linkedin_unwired_refuses_in_words` |
| Singles | 8 | S1 census drift (`test_d15_delivery_records.py::ProducerCensusTests::test_census_validates_clean_and_unmoved`), S2 resume identity (`test_gapfix_task_identities.py::SpawnIdentityTests::test_resume_mints_a_fresh_identity`), S3 ensure dict shape (`test_mediaorgans_wiring.py::TestWeeklyContentJob::test_ensure_registers_the_job_idempotently`), S4 drafts header (`test_presentation_phase3b.py::DraftsTests::test_list_frames_the_batch_verbatim`), S5 group-command silence (`test_telegram_dm_loop.py::test_group_command_answered_once_across_surfaces`), S6–S8 WhatsApp caption placement (`test_whatsapp_button_forms.py::MediaFormTests::test_menu_on_its_banner_rides_a_followup_list`, `test_video_note_keyboard_rides_a_native_followup`, `test_voice_note_keyboard_rides_a_native_followup`) |
| The 1 error | 1 | `test_telegram_dm_loop.py::test_group_bot_post_observation_resolves_deferral` (`NM_TEST_TMPDIR` unset) |

Cluster C is now the largest remaining cluster at 1 (the other
fake, C2) — the next natural slice is the remaining clusters
C/D/E, largest first; the presentation ticket-render timing flake
slice 206 recorded is still its own small follow-up (it did not
fire in this slice's runs).

## Files changed

- `tests/test_mediaorgans_wiring.py` — the new
  `_call_with_scheduler_grant` helper (Scheduler's own
  `grant_for_tool`, minimal mode) and the 3 cluster-F call sites
  routed through it (31 insertions / 9 deletions).
- `docs/CAPS_SWEEP_SLICE208.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s208/` —
  `probe_grant.py` (grant-mechanism probe),
  `test_mediaorgans_wiring_fixed.py` (negative-control restore
  source), `failset.py` (junitxml extractor),
  `social_args.txt` (the 49-file organ list), `runs/`
  (`touched_file_before/after`, `cluster_after/negctrl`,
  `social_after/after_iso` + `*_failset.txt`,
  `neighbours9_after/after_iso` `.txt/.xml`), `ruff/` (base
  blob + base/after outputs), `doctor.log` (exit 0,
  14 ✓ / 8 ✗), `iso_home/` + `iso_nmhome/` +
  `iso_home_n9/` + `iso_nmhome_n9/` (isolated pytest homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the 8 moved files), `tmp/` (pytest TMPDIR).
