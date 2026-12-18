# CAPS sweep — slice 60: slice-48 leftovers (two pre-existing neighbour failures)

Branch: `feat/games-classes-improve-slice60`, base `9759d86` (slice 59 head).
Worktree: `~/workspace/nomorals-2.0-gc-s60`. Scratch/probes:
`~/workspace/cap-sweep-scratch/s60/`.

## Verdicts at a glance

| # | Item | Verdict |
|---|------|---------|
| 1 | `test_games_hardening::test_mafia_roles_never_reach_another_players_view` | Fixed — test-side fixture bug, NOT a leak. The rig seated only 2 humans; mafia declares `min_humans = 3`, so the room stayed a WAITING lobby and `setup()` never dealt roles. The view layer itself was proven leak-free (probe below). Test now seats the third human and pins the waiting-lobby state too. |
| 2 | `test_audit_fix_agents::test_unified_due_jobs_persists_decisions` | Fixed — stale test expectation, NOT a missing file/dir. Plain `due_jobs()` is a pure peek since the scheduler merge (`edaa14d`): it computes verdicts on copies and makes no decision, so nothing is ever written. The test pinned the pre-merge contract. Test now claims (`mode="claim"`) and proves the decision survives a fresh start; the misleading H-9 comment in production was corrected to name claim mode. |

Both failures were reproduced on the pristine base first, exactly as
slice 48 left them. Neither turned out to be the defect the task
brief hypothesised (no role leak; no missing parent dir / wrong home)
— the evidence for each is below.

## 1. Mafia roles — fixture seated too few humans, no leak

Baseline (pristine base, alone): **1 failed**
(`AssertionError: {} is not true` at `tests/test_games_hardening.py:294`,
the `assertTrue(roles)` rig check — the leak assertions were never reached).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s60/tmp ~/.venv-s10/bin/python -m pytest tests/test_games_hardening.py::HiddenInfoTests::test_mafia_roles_never_reach_another_players_view -p no:cacheprovider`

Root cause: `MafiaGame` (`nomorals/games/games/medium.py:647`) declares
`min_humans = 3` with the comment "Three humans must be seated before
the table opens; below that, start() holds a lobby instead", and
`GameEngine.start` (`nomorals/games/engine.py:1305`, A5) opens a WAITING
lobby — "no AI seats, no state, no setup — roles and boards are dealt
only once the humans are actually seated (see `_activate_lobby`)".
The test started with Ada (host) and joined Bola — 2 humans — so the
room stayed `waiting` and `room.state["roles"]` was never populated
(`None`, not `{}`-with-roles). The rig assertion failed before any
view was ever built.

The view layer was checked, not assumed: probe
`~/workspace/cap-sweep-scratch/s60/probe_mafia_3humans.py` seats Ada,
Bola, then Carol and prints every state:

- after start: `status=waiting`, `roles: None`; after Bola joins:
  still `waiting`, `roles: None`; after Carol joins: `status=active`,
  `roles={'telegram:111': 'town', 'telegram:222': 'town',
  'telegram:333': 'town', 'ai:mafia:0': 'mafia', 'ai:mafia:1': 'town'}`,
  `mafia: ['ai:mafia:0']` (the house is the mafia; humans are town).
- Each human's `table_view` carries only their own role entry
  (`roles={own key: 'town'}`), no `"mafia"` key in the view state;
  the shared view (`viewer_key=None`) carries neither `"roles"` nor
  `"mafia"`. That is `MultiGame.view_state`
  (`nomorals/games/games/base.py:576`): `"per_player"` keeps only the
  viewer's own entry, `"hidden"` (and any unknown mode) is popped,
  failing closed. `MafiaGame.describe_state` likewise reports only
  night/phase/alive names — no roles. No production change was needed.

**Fix (test-side):** the test now asserts the waiting lobby explicitly
(`status == "waiting"`, no `"roles"`/`"mafia"` in state after 2 humans
— nothing exists that could leak before the table opens), joins Carol
(the file's existing third fixture player), asserts `status ==
"active"`, and runs the view assertions over all three viewers
(Ada, Bola, Carol).

After: **`tests/test_games_hardening.py` 13 passed** (was 12 passed /
1 failed).

## 2. Due-jobs persistence — peek makes no decision, so nothing persists

Baseline (pristine base, alone): **1 failed**
(`FileNotFoundError: .../jobs.json` at `tests/test_audit_fix_agents.py:316`,
`path.read_text()`).
Reproduce:
`TMPDIR=~/workspace/cap-sweep-scratch/s60/tmp ~/.venv-s10/bin/python -m pytest tests/test_audit_fix_agents.py::test_unified_due_jobs_persists_decisions -p no:cacheprovider`

Root cause (NOT the brief's hypothesis): the path is fine — `tmp_path`
exists and `UnifiedScheduler.save()` already creates parent dirs
(`store_path.parent.mkdir(parents=True, exist_ok=True)`). The file is
never written at all, because plain `due_jobs()` is a pure peek since
the scheduler merge `edaa14d` (2026-12-12):

- `due_jobs(mode="peek")` (the default) calls `apply_missed_policy`
  with `mutate=False`, which computes the verdict on a
  `copy.deepcopy(job)` — the real job's `next_run` is never advanced
  — and the `save()` at the end is gated on `mode == "claim"`.
- The test was written in the audit fix `73e1daf` (2026-12-10, H-9),
  when `due_jobs()` had no mode parameter: it always applied the
  missed policy (mutating) and persisted when `persist_due_decisions`
  was true, with the comment "due_jobs() decisions are persisted, not
  just computed — a restart after due_jobs() sees the same next_run
  the views saw". The merge changed the default contract under the
  test and never updated it. The `__init__` H-9 comment was left
  behind too, still promising persistence inside unqualified
  `due_jobs()`.

Proven live (`~/workspace/cap-sweep-scratch/s60/probe_due_jobs.py`):
peek leaves `job.next_run` unchanged and writes no file; claim
advances `next_run`, writes the file with `on_disk next_run ==
in-memory next_run`, and a fresh `UnifiedScheduler(store_path=path)`
loads the same advanced `next_run` and reports nothing due — the
decision survives the restart. Opt-out under claim writes no file.

A peek-mode write would have been a fake fix: it would persist the
STALE `next_run` (no decision was made), so a fresh store would fire
the job again — the file existing is not the property; the decision
surviving is. The canonical executor flow is peek → execute →
`mark_fired` (which persists via `_save_best_effort`), and no
production caller drives `UnifiedScheduler.due_jobs` directly except
through the facade passthrough, so the peek default is deliberate
and stays.

**Fix:** test-side — `test_unified_due_jobs_persists_decisions` now
claims (`due_jobs(mode="claim")`) and additionally constructs a fresh
store from the file, asserting it loads the same advanced `next_run`
and reports nothing due (the H-9 guarantee, across a fresh start).
The sibling `test_unified_due_jobs_opt_out_does_not_persist` now
claims too: a bare peek never writes, so asserting no file after a
peek proved nothing about the flag — only a claim that would
otherwise persist does. Production-side, the misleading H-9 comment
in `UnifiedScheduler.__init__` now names `due_jobs(mode="claim")`
and says a bare peek makes no decision to persist (comment only, no
behaviour change).

After: **`tests/test_audit_fix_agents.py` 33 passed, 2 skipped**
(was 33 passed / 2 skipped / 1 failed — the 2 skips are pre-existing).

## Test numbers (baseline → after, pristine base 9759d86)

| File / combination | Before | After |
|---|---|---|
| test_games_hardening.py | 12 passed / 1 failed (13 total) | 13 passed |
| test_audit_fix_agents.py | 33 passed / 2 skipped / 1 failed (36 total) | 33 passed / 2 skipped |
| test_games_hardening.py + test_audit_fix_agents.py | 1 failed each | 47 passed / 2 skipped (49 total) |
| Neighbours: test_scheduler_facade_parity.py + test_scheduler_root_round.py | (not run before) | 12 + 24 passed, 0 failed |
| All four files combined | — | 83 passed / 2 skipped (85 total), exit 0 |
| test_games_quit_hygiene.py + test_games_slice1.py | (not run before) | 44 passed, 0 failed |

Note: this repo's pytest does not print the usual `N passed, M
failed in Xs` summary line (output ends at the short test summary);
counts above are from the dots lines and `--collect-only` totals.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s60/boot-home`), `TMPDIR` pointed at
the scratch tmp, under `~/.venv-s10/bin/python`: **exit code 0**.
`scipy 1.18.1` imports cleanly under the venv — **the scipy top-up
fixed the exit-1 slice 59 reported** (doctor now runs to completion).
The doctor does **not** print "Devon: ready", so that line is not
claimed. Same honest caveats as prior slices: the doctor warns no
LLM provider is configured (scripted mock provider), native
accelerators fall back to pure Python, and several rungs are not
provisioned on this machine (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb — all reported as "provisions on
demand" / probe-only, not boot failures).

## Leftovers

- `tests/test_gapfix_unified_scheduler.py` has **2 pre-existing
  failures on the pristine base**, verified by restoring this
  slice's three files to HEAD and re-running (both fail identically):
  `test_ensure_idempotent_same_spec` (`assert second is first` —
  identity, while slice 59's head commit says the `ensure_job`
  contract is "equality/status-only, not identity", so this test
  looks like one slice 59's contract change left behind) and
  `test_tick_tool_builds_stack_from_home_when_boot_never_ran`
  (`assert result["fired"] == 1`, got 0). Both fail alone as well as
  in the combined neighbour run, and neither touches anything this
  slice changed (this slice's only production edit is a comment).
  Out of scope here — the next slice's problem, not this one's.
- Live verification still owed on the user's box (unchanged from
  prior slices): nothing here needed a live Telegram tap, but the
  mafia lobby activation (3 humans → table opens, roles dealt) and
  the per-player role views should be eyeballed in a real group chat
  once.
