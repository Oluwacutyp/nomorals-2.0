# Caps sweep — slice 113: resolve the L3 → L5 training group (3 of 8 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–112
adjudicated the class-(c) items, the L2 → L3 group (7) and the
L3 → L4 group (4), leaving **64**, all class (b). This slice takes
the next-smallest debt group — **L3 → L5, 8 violations** — and
resolves **3 of them**: the training-run composition chain
(`training/brain_tools.py:126,152`, `training/run_plan.py:235`), by
pin adjudication on the slice-110/111/112 evidence standard. The
violation count drops 64 → **61**. The other 5 (all in
`cognition/surfaces.py`) need the registration/callback inversion
the slice-109 redesign calls for — a boot-wiring redesign bigger
than this slice — and are diagnosed with evidence below as
leftovers. No production code was changed: every fix is a pin
adjudication in `tests/test_layering.py` (plus one-number
consequences in `ARCHITECTURE.md`). No other debt group was touched;
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s113`, base `e67f1409`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s113/tmp`.

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s113/upward_violations_before.txt`):
   **64 unique lines**. The L3 → L5 group is exactly the 8 slice 109
   listed — confirmed, not trusted blindly (line numbers shifted +1
   in `cognition/surfaces.py` vs slice 109, from slice 112's added
   import line above them; same violations).
2. For each of the 8, read the importing module, the import line, what
   the imported name is used for, and the target module's layer and
   full import list; then ran tree-wide static-importer scans for
   every candidate pin (scripts using the test's own
   `imported_nomorals` / `module_layer` / `layer_of_dotted`, saved as
   `~/workspace/cap-sweep-scratch/s113/pin_check.py` and
   `pin_check2.py`). A pin was accepted only if it satisfies the
   test's own rule — `max_imported <= L <= min_importer_layer` — for
   ALL of the module's imports and importers, and the full scan with
   the pins applied was run before editing to prove zero new
   violations (`simulate.py`: 64 → 61, exactly the 3 training lines
   removed, 0 added).
3. Alternatives (move helper down / inject / re-point / pin the
   importer / pin the target) were tested per item and rejected with
   evidence (see the per-item tables).

## The L3 → L5 group — per-item diagnosis and fix

### Items 6–8 (FIXED) — the training-run composition chain

| Fact | Evidence |
|---|---|
| Import lines | `training/brain_tools.py:126`, inside `start()`: `from ..self_improvement import SelfImprovementJob` (drives the durable collect → curate → train → evaluate → promote pipeline in the foreground, only with `confirm=yes`). `training/brain_tools.py:152`, inside `status()`: `from ..agents.cognition import SelfImprovementStatus` (the retraining-policy decision + run stats). `training/run_plan.py:235`, inside `plan_run()`'s no-dataset branch: `from ..self_improvement import SelfImprovementJob` — `SelfImprovementJob(context).status()["decision"]` supplies the policy verdict when no dataset is named. |
| Use | All three load-bearing and genuine: `start` is Devon's only way to start a real training run from the brain; `status` is the policy/runs surface; `plan_run`'s no-dataset branch is the dry-run plan's data-availability verdict. |
| Targets' layers | `nomorals.self_improvement` L5 (pin; TOP_LEVEL 7 as an entry point) and `nomorals.agents.cognition` L5. Neither can be pinned down: `self_improvement.py` imports `missions` (L5) + `training.*` (L3) → `max_imported` 5; `agents/cognition.py` imports agents siblings + `self_improvement` (L5) + `cognition.thinking/trajectories` (L3) → `max_imported` 5. Both are genuinely L5 organs. |
| Importers' layers | `training.brain_tools` L3, `training.run_plan` L3 (package). Neither can stay L3 while importing L5 — that is the violation. |
| Move down? | Rejected: `SelfImprovementJob` (659 lines, imports `missions` + `training.*`) and `SelfImprovementStatus` (a function over the agent cognition context, `agents/cognition.py:1242`) are the self-improvement organ and the agent-cognition status — moving either down out of `agents/` / the top level is a package move, out of scope. |
| Inject? | Rejected: the tool functions are invoked by the tools registry by dotted name with `(context, **kwargs)` — there is no L5 caller in the path to inject from. `tools/trainruns` (L4) re-exports `brain_tools.register`; threading a job class through the registry would move the L5 import into the L4 tool surface (a new violation there) or churn the registry's calling convention for one tool. The pin chain below states true facts with zero behaviour risk. |
| Re-point? | No lower-layer home exists for either name: `SelfImprovementJob` is defined only in `self_improvement.py:135`; `SelfImprovementStatus` only in `agents/cognition.py:1242` (tree-wide grep). |
| Ruling | **Pin the importers, as a chain: `nomorals.training.brain_tools` → L5, `nomorals.training.run_plan` → L5, `nomorals.tools.trainruns` → L5** (option (iv), the slice-111 service-pin / T1.6 composition-pin precedent). The modules ARE the L5 composition layer by role: `brain_tools`' own docstring says it exists by "composing the existing pieces — `run_plan`, `TrainingRegistry` and `SelfImprovementJob`"; `run_plan` plans runs for that same pipeline; `trainruns` is the thin re-export of `brain_tools.register` that the registry loads dynamically by name. The data engines (`training.registry`, `dataset`, `backends`, `policy`, `collect`, `preprocess`, `conditioning`) stay L3 — only the two composition modules are pinned, the same shape as finance's agent-facing modules pinned L5 with the ledger-facing remainder at L4. |

Pin-rule checks (from `pin_check.py` / `pin_check2.py`, the test's
own scan):

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Rule |
|---|---|---|---|
| `training.brain_tools` → 5 | core L1, `training.registry`/`run_plan` L3, `self_improvement` L5 (`:126`), `agents.cognition` L5 (`:152`) → 5 | `tools.trainruns` (L4 at base, L5 once pinned) → 5 | 5 <= 5 <= 5 ✓ |
| `training.run_plan` → 5 | core L1, `training.*` L3, `self_improvement` L5 (`:235`) → 5 | `training.brain_tools` (L3 at base, L5 once pinned), `cmdline.commands.train` (L7) → 5 | 5 <= 5 <= 5 ✓ |
| `tools.trainruns` → 5 | `training.brain_tools` L3 at base (`:16`), L5 once pinned → 5 | **none** — the registry loads it dynamically by name (`registry.py:3552` lists `"trainruns"` as a string) | 5 <= 5 <= ∞ ✓ |

The `trainruns` pin is not an extra pin in the unrelated sense: it
is the third link of the same chain — pinning `brain_tools` to L5
without it would create a NEW L4 → L5 violation at
`tools/trainruns.py:16`, so the chain is one resolution, not three
independent ones. Each link states a verifiable fact about the
module's role (composition surface over L5 organs, registry-loaded
by name), not an excuse for a higher-layer role — the slice-111
rejection of cascade-pinning `planning.failures`/`config` does not
apply here, because there the target was genuinely L3 by role (a
projection *into* `WorldGraph`); here every link genuinely composes
L5 organs. The simulation confirms zero new violations.

### Items 1–5 (LEFT OVER) — `cognition/surfaces.py` → L5 ticks

| Fact | Evidence |
|---|---|
| Import lines | `:178`, inside `_hand_off_fix`: `from ..agents.upgrade_queue import UpgradeQueue` — `UpgradeQueue(context).propose(...)` seeds the upgrade ticket for an approved failure-loop fix. `:428`, inside `cognition_action`'s `weakness_approve` branch: `from ..autonomy.weakness import weakness_approve`. `:477`, `golden_run` branch: `from ..missions.golden import run_golden_suite`. `:484`, `mission_health` branch: `from ..missions.golden import mission_health_tick`. `:491`, `braineval_feed` branch: `from ..agents.improvement import braineval_feed_tick`. |
| Use | All five load-bearing: the failure-loop approve handoff, the weakness-approve seam, the golden-run and mission-health ticks, and the braineval feed tick — the actions `cognition_action` exists to surface. |
| Targets' layers | All L5, none pinnable down: `agents.upgrade_queue` imports agents siblings (`evolution`, `notifier`, `research_digest`, `research_swarm`) → `max_imported` 5; `autonomy.weakness` imports `agents.autonomy_ledger` + `agents.upgrade_queue` → 5; `missions.golden` imports `.mission`/`.progress` + `autonomy.weakness` → 5; `agents.improvement` imports agents siblings + `cognition.surfaces` → 5. |
| Move down? | Rejected: each tick is built on its organ — `UpgradeQueue` (716 lines, agent evolution/notifier stack), `weakness_approve` (`weakness.py:1013`, 1,093-line organ), `run_golden_suite`/`mission_health_tick` (`golden.py:939,983`, 1,035-line organ importing `llm.benchmarks` + `cognition.surfaces` itself), `braineval_feed_tick` (`improvement.py:820`, 886-line organ). Moving any of them down drags its organ with it — package moves, out of scope. |
| Re-point? | No lower-layer home exists for any name (tree-wide grep): `UpgradeQueue` only in `agents/upgrade_queue.py:145`; `weakness_approve` also exists in `tools/autonomy.py:106` but that is a different entity (an L5 tool wrapper taking `context`, not the `(db, weakness_id, context=...)` function surfaces calls) and L5 anyway; `run_golden_suite` / `mission_health_tick` / `braineval_feed_tick` each defined once, in their L5 organ. |
| Pin the importer? | Rejected: `cognition.surfaces` has `max_imported` 5 (these very lines), so L4 fails the pin rule; pinning it to L5 would create NEW violations — its static importers include `cognition.failure_loop` (L3, `:496,530`) and `tools.representation` (L4, `:179`). (Slice 112 already proved this for the L4 case.) |
| Inject? | Considered and NOT taken — it is the correct redesign, but bigger than this slice. The slice-112 `frame=` precedent does not transfer cleanly: the framer had exactly one production caller (`agents/partner/runtime_cognition.py`, L5) and one call site. These five ticks have FIVE call sites across TWO functions (`cognition_action`'s four action branches + `_hand_off_fix`), and `_hand_off_fix` has a second, L3 caller — `cognition/failure_loop.py:530-531` (autonomous mode hands each applied fix to the upgrade queue) — which has no L5 caller to inject from either. The callers of `cognition_action` are the brain tool `cognition` (registered in `surfaces.register` itself, inside L3 — no L5 caller in that path) and the CLI (`cmdline/commands/cognition.py`, L7). Threading five callables through those paths, or a module-level tick registry, needs a boot-wiring decision (where registration happens, ordering guarantees, what the standalone tool/CLI path does when nothing is registered) — a cross-tree API change, not a one-function kwarg. That is the slice-109 redesign ("the L5 organs should push into the L3 surfaces (registration/callback at boot)"), and it belongs to its own slice. |
| Ruling | **Leftover.** The 5 lines stay violations (64 → 61 counts only the training 3). See Leftovers for the redesign each needs. |

### What was NOT done (tested, rejected)

- **Pin any of the 6 L5 targets below L5.** Every target has
  `max_imported` 5 on its own imports (agents/autonomy/missions
  siblings) — the pin rule fails on the target side for all six.
- **Pin `cognition.surfaces` to L4 or L5.** L4 fails on its own
  imports (`max_imported` 5); L5 would create new violations
  (`cognition.failure_loop` L3, `tools.representation` L4).
- **Pin `training.brain_tools` / `training.run_plan` to L5 without
  `tools.trainruns`.** Creates a new L4 → L5 violation at
  `tools/trainruns.py:16` — the chain is one resolution.
- **Move `SelfImprovementJob` / `SelfImprovementStatus` /
  `UpgradeQueue` / the tick functions down.** Each is built on its
  organ; a package move, out of scope.
- **Re-point any import at a same-name lower module.** The only
  same-name hit, `weakness_approve` in `tools/autonomy.py:106`, is a
  different function and L5 anyway.
- **Inject the ticks into `cognition_action` / `_hand_off_fix`.**
  Correct direction, wrong size for this slice (see items 1–5):
  five call sites, two functions, an L3 second caller, and no L5
  caller in the brain-tool path — needs a boot-wiring decision.
- **Re-pin any other module.** No other pin was changed; the
  remaining 61 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 3 new pins + comments: `training.brain_tools` → 5, `training.run_plan` → 5, `tools.trainruns` → 5. `LAYERS` comment for `training` notes the two modules pinned L5 (comment-only; the finance comment is the precedent). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 117 → 120 (both mentions). |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 117 → 120 entries; `KNOWN_VIOLATIONS` stays 21
pairs; `KNOWN_DYNAMIC_IMPORTS` untouched.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before (base `e67f1409`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 64 violations | FAIL — **61 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 3
deleted training lines — no other line moved, no new pair appears,
and no L3 → L5 training line remains. `test_no_upward_imports`
still fails — the remaining 61 are class-(b) debt, reported
explicitly, not claimed passing.

### Neighbours + own tests

Neighbour set (9 files: `test_layering.py`,
`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`,
`test_world_prosperity.py`, `test_slots_quickstart.py`,
`test_wager_integrity.py`, `test_finance_standalone.py` — 221 tests):

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | 217 / 3 / 1 — **identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

(`test_16_layering_green` in `test_fix17_weaknesses.py` runs
`tests/test_layering.py` as a subprocess and expects it green; it
still fails while the 61 class-(b) violations remain, as before.)

Own test files of the touched modules
(`test_gapfix_train_quick.py`, `test_gapfix_train_status.py`,
`test_gapfix_train_continual.py`, `test_gapfix_train_distill.py`,
`test_gapfix_finetrainers.py`, `test_cognition_training_notice.py` —
72 tests):

| | before | after |
|---|---|---|
| passed / failed | 70 / 2 | 70 / 2 — **identical failure names** |
| failures | `test_gapfix_train_continual.py::JobTests::test_ensure_continual_update_job_is_idempotent`, `test_gapfix_train_distill.py::JobTests::test_ensure_distill_job_is_idempotent` | same two, unchanged |

Both failures are pre-existing and unrelated to this slice (job
`ensure_*` idempotency assertions in the continual/distill job
tests; no production code was changed, so no behaviour could have
moved them) — they fail identically before and after.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.training.brain_tools` 5, `nomorals.training.run_plan` 5,
`nomorals.tools.trainruns` 5, `nomorals.self_improvement` 5,
`nomorals.agents.cognition` 5, `nomorals.cognition.surfaces` 3.
`MODULE_PINS`: 120.

Behaviour probes (no production code changed, so these confirm the
pin-only change disturbed nothing — every seam still runs):
- `brain_tools.status(ctx)` (in-memory DB context) → policy dict
  with `data_available` / `reasons` / `runs` / `should_retrain` —
  the `:152` leg through `agents.cognition.SelfImprovementStatus`
  still runs.
- `brain_tools.plan(ctx)` (no dataset) → `ready False`, blocker
  `"no training data available — no training data"` — the `:235`
  leg through `SelfImprovementJob.status()` still runs.
- `brain_tools.start(ctx, confirm="no")` → `ok False`,
  `needs_confirmation True` — the confirm gate still refuses.
- `trainruns.register is brain_tools.register` — the thin re-export
  still binds the same function.
- `run_plan.conditions_status()` → `ok True`;
  `run_plan.backend_status(ctx)` → `backends` / `configured` /
  `gpu` keys.
- Full probe script: `~/workspace/cap-sweep-scratch/s113/probes.py`.

### Ruff on touched files

- Before (base blob of `test_layering.py`): 3 errors (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–112 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s113/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s113/tmp`.

- Exit code: **0**, single attempt, ~244 s (~4 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 91.1GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–112.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s113/doctor.log`.

## Leftovers

### Remaining violations: 61 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L3 → L5 group is 3/8 closed — the 5
`cognition/surfaces.py` lines remain. The 61 class-(b) redesigns
are spelled out in the slice-109 doc
(`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are for later
slices — none was touched here. Next smallest groups: L4 → L6 (2),
L5 → L6 (1), L4 → L7 (1), L5 → L7 (2), then the L4 → L5 bulk (50).

#### The 5 leftover L3 → L5 lines — the redesign each needs

All five live in `nomorals/cognition/surfaces.py` (L3) and need the
same inversion: the L5 organs push into the L3 surface instead of
the surface pulling them (slice-109 redesign). Concretely, one of:

1. **Tick registry at boot** — `surfaces` exposes
   `register_cognition_tick(name, fn)`; the L5 organs (or the
   partner runtime, which already imports `surfaces`) register
   `weakness_approve` / `run_golden_suite` / `mission_health_tick` /
   `braineval_feed_tick` and the upgrade-queue proposer at boot, and
   `cognition_action` / `_hand_off_fix` dispatch through the
   registry. Needs a boot-wiring decision: where registration
   happens, ordering guarantees (the brain-tool `cognition` path
   runs through `surfaces.register` itself), and what the standalone
   tool/CLI path returns when a tick is not registered (honest
   "not wired" vs today's live tick).
2. **Move the dispatch up** — the five action branches leave
   `cognition_action` and are handled by the L5 runtime/CLI caller,
   with `COGNITION_ACTIONS` split into L3 actions and L5 actions.
   Same boot-surface questions as (1), plus the chat/CLI action
   lists change.
3. **Move the tick functions down** — rejected as a package move in
   this slice (each tick is built on its L5 organ); only viable if a
   later slice splits one of the organs (`missions/golden`,
   `autonomy/weakness`, `agents/improvement`, `agents/upgrade_queue`)
   into a leaf engine + an L5 shell, and the leaf is what surfaces
   calls.

The `_hand_off_fix` leg is the hardest of the five: it has a second
caller, `cognition/failure_loop.py:530-531` (autonomous mode), which
is itself L3 and has no L5 caller to inject from — whatever seam is
chosen must serve both callers, or the failure loop's autonomous
handoff must be re-routed through the same registry.

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 61 class-(b)
  violations are repaired.
- `test_ensure_continual_update_job_is_idempotent` and
  `test_ensure_distill_job_is_idempotent` fail in this worktree —
  pre-existing, unrelated to layering (job `ensure_*` idempotency);
  they fail identically before and after this slice.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's
  side finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the L3 → L5 group.

## Files changed

- `tests/test_layering.py` — 3 new pins + comments; `LAYERS`
  comment for `training`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 117 → 120 (both mentions).
- `docs/CAPS_SWEEP_SLICE113.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s113/` —
  `upward_violations_before.txt` (64, base),
  `upward_violations_after.txt` (61), `layering_before.txt`,
  `layering_after.txt`, `neighbours_before.txt`,
  `neighbours_after.txt`, `neighbours_collect.txt`,
  `owntests_before.txt`, `owntests_after.txt`, `pin_check.py`,
  `pin_check2.py` (static-importer scans),
  `simulate.py` (pre-edit full-scan simulation of the 3 pins),
  `dump_violations.py`, `probes.py`, `test_layering_base.py` (base
  blob for the ruff before-count), `doctor.log`, `nm_home/` (fresh
  doctor home).
