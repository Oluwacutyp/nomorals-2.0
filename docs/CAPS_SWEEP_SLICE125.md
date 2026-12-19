# Caps sweep — slice 125: the tools/visuals_standalone subgroup (2 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–124
worked them down to **21**, all class (b). This slice resolves the
`tools/visuals_standalone.py` subgroup — both of its lines, against
the one target organ `nomorals.visuals.standalone` — by pinning the
composed importer module at L5, the T1.6 shape (slice 116 stream
pin, slice 117 finance pin, slice 118 core_surfaces pin, slice 119
craft pin, slice 120 sync pin, slice 121 federated_search pin,
slice 122 power pin, slice 123 legal/tools + identity_standalone
pins, slice 124 ta pin). The violation count drops 21 → **19**. No
production file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
14 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s125`, base `86a3f900` (slice
124 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s125/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s125/upward_violations_before.txt`):
   **21 unique lines** (22 lines in the file: one header line). The
   2 visuals_standalone lines are at `tools/visuals_standalone.py:22`
   and `tools/visuals_standalone.py:23` — the same violations slice
   109/116 listed, line numbers confirmed at base (unchanged since
   slice 109).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER LINE, as the task required for this
   two-line subgroup — and found both legs are genuine
   composition, not mechanical reaches (see below), so one pin
   covers both lines. The split-decision question was asked and
   answered with evidence per line, not assumed.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–124
   shape): 21 → 19, exactly the 2 visuals_standalone lines removed,
   0 added. The target-down alternatives were simulated the same
   way (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   module's own test file.

## The 2 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/visuals_standalone.py:22` | `nomorals.visuals.standalone` | `visuals_action` as `_action` |
| 2 | `tools/visuals_standalone.py:23` | `nomorals.visuals.standalone` | `visuals_status` as `_status` |

Note on the shape: unlike the ta/notifier slices, these are
TOP-LEVEL imports — the whole module is a thin front door over
`visuals.standalone`: `register` attaches exactly two tools
(`visuals_status`, `visuals_action`), each of which does nothing
but call through to the imported function (plus a `_home_of`
lookup). The layering rule is about the dependency either way;
the pin states the dependency's level.

## Per-line decisions, with evidence

### Line 1 (`:22`, visuals_action) — PIN, genuine composition

`visuals_action_tool` exists only to dispatch to
`visuals.standalone.visuals_action` — its body is the out-dir
default plus a straight pass-through of all 13 parameters
(`action`, `home`, `spec`, `target`, `title`, `out_dir`, `root`,
`symbol`, `depth`, `limit`, `verb`, `port`, `surface`,
`profile_kind`, `render`). The module docstring says so: the
revived surfaces are "all dispatching through
:func:`nomorals.visuals.standalone.visuals_action`". The consumed
name is defined only in `visuals/standalone.py:239` (tree-wide
grep: no other module defines `visuals_action`), and it IS the
organ's brain-tool dispatch — there is no lower-layer home for it.
The probe drives the leg: `visuals_action(action="profile",
spec={"kind": "scene", "objects": []}, profile_kind="termux")`
returns `ok True, target "live"` — proving the import executed (a
failed import would raise `ModuleNotFoundError` at register time
instead, since the import is top-level).

### Line 2 (`:23`, visuals_status) — PIN, genuine composition

`visuals_status_tool` is a one-line call to
`visuals.standalone.visuals_status(_home_of(context))` — the tool
adds nothing but the home lookup. Same evidence: `visuals_status`
is defined only in `visuals/standalone.py:119`, it IS the organ's
measured-status entry point, no lower-layer home. The probe drives
the leg: `visuals_status()` returns `ok True` with the `codegraph`
module present, bridge idle (`running_ports []`), limits uncapped
(`capped []`) — proving the import executed.

### The split question — asked per line, answered the same way

This subgroup has two different consumed names from one target
module, so a single pin was NOT assumed honest for both: each leg
was checked for a mechanical reach (a lower-layer name reached
through an L5 module) versus genuine composition. The verdict is
the same for both, on the same evidence: each consumed name is
defined ONLY in the L5 standalone module, each tool's whole job
is the pass-through to that name, and no leg has a lower-layer
home to re-point at or move down to. One pin therefore honestly
covers both lines — a split fix would be two different spellings
of the same wrong move (see the chain simulations: every
target-down variant adds violations).

### The composer pin — `tools/visuals_standalone` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it the reviver of "the surfaces that had no brain caller — `codegraph.callgraph_scene`, bridge start/stop/status, and `profile.pick_target` — plus measured status and a real render probe, all dispatching through `nomorals.visuals.standalone.visuals_action`". Without that composition the two brain tools have no job. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:21`), `visuals.standalone` (L5, `:22`/`:23`) — everything except the two L5 legs is L1. |
| Static importers (`min_importer`) | **None** — no module in the tree imports `tools.visuals_standalone` statically (tree-wide grep; the only other importer is a test). The tools registry loads it dynamically by dotted name (`registry.py:3537` `"visuals_standalone"`, loaded via `registry.py:3452` `import_module(f"{__package__}.{name}")`). So 5 <= 5 <= (no importer). |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123), `tools/ta` (slice 124) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/visuals` itself, pinned L5 over the SAME visuals organ ("a tool *surface* over the L5 visuals organ (the scene spec + renderer ladder), not an L4 foundation tool"). |

### The target module — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `visuals/standalone` | 5 (`visuals.limits` `:42`, `visuals.annotations` `:148`, `visuals.idle` `:162`, `visuals.bridge` `:174`/`:291`/`:292`, `visuals.render` `:192`/`:262`/`:283`, `visuals.codegraph` `:270`, `visuals.profile` `:313` — all intra-organ L5) | 4 (`tools/visuals_standalone` `:22`/`:23`; plus `agents/partner/runtime_meta` L5 `:2358`, `cmdline/commands/visuals` L7 `:15`) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. It composes its own L5 organ (limits, annotations, idle, bridge, render, codegraph, profile). |
| `visuals` (package) | 5 (organ package pin) | — | Stays L5; the `:22`/`:23` lines attribute to the standalone submodule, not the package. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, three
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/visuals_standalone`) | 21 → **19**: the 2 visuals_standalone lines removed, **0 added** ✓ |
| B. Chain: the visuals.standalone target → L4 | 21 → **30**: 2 removed, **11 ADDED** — the standalone strands its own L5 imports: `visuals.limits` (`:42`), `visuals.annotations` (`:148`), `visuals.idle` (`:162`), `visuals.bridge` (`:174`/`:291`/`:292`), `visuals.render` (`:192`/`:262`/`:283`), `visuals.codegraph` (`:270`), `visuals.profile` (`:313`). |
| C. Chain: the target + its L5 imports → L4 | 21 → **28**: 2 removed, **9 ADDED** — the chain strands the next rung down: `visuals.annotations` → `visuals.spec` (`:31`), `visuals.bridge` → `visuals.flight` (`:46`) / `visuals.interactive` (`:47`) / `visuals.tags` (`:49`), `visuals.codegraph` → `visuals.spec` (`:25`), `visuals.idle` → `agents.workflow.store` (`:175`) / `agents.plan.store` (`:183`), `visuals.profile` → `visuals.spec` (`:16`), `visuals.render` → `visuals.spec` (`:33`). |

Every target-down variant fails mechanically: the standalone
composes its own L5 organ, so pinning it down strands its
intra-organ imports — and the full chain strands the next rung
too (slice 119's lesson, at organ scale, again). The composer pin
wins on mechanics alone; no role-vs-mechanics judgement is needed
for the target side. (Slice 120's mechanically-clean-but-role-
rejected chain and slice 122's single-leg-clean chain do not arise
here: no target-down variant is even mechanically clean.)

- **Move the consumed pieces down.** The `:22`/`:23` names ARE
  the organ's entry points (`visuals_action`,
  `visuals/standalone.py:239`; `visuals_status`,
  `visuals/standalone.py:119`). There is no lower-layer home for
  either; moving them is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide grep for each definition — see the
  per-line evidence).
- **Inject the action/status into the tools.** Rejected: the
  tools registry loads `tools/visuals_standalone` dynamically by
  dotted name; there is no L5 caller in the path to inject from.
  Threading either through the registry would move the L5 import
  into the L4 registry (a new violation there). The slice-112
  `frame=` precedent does not transfer: the framer had exactly
  one L5 production caller; here there is none on the tool path.
- **Split the module** (move the two actions into a new L5 module,
  leaving the rest at L4). Rejected as vacuous: the file is one
  `register` with two actions that are both pass-throughs over
  the same standalone module — the actions ARE the module's face
  over the organ; a split would be a rename for the same outcome
  as one pin.
- **Pin `tools/visuals_standalone` below L5.** Fails on its own
  imports (`max_imported` 5 via the two L5 legs).
- **Re-pin any other module.** No other pin was changed; the
  remaining 19 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.visuals_standalone` → 5, in the T1.6 agent-composition block after `tools.ta`); new `test_tools_visuals_standalone_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 140 → 141 (both mentions). |
| `docs/CAPS_SWEEP_SLICE125.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 140 → 141 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_tools_visuals_standalone_composition_pin`
asserts the composition contract: the pin value
(`tools.visuals_standalone` 5, the `tools` package still L4,
`visuals.standalone` still L5, the `visuals` package still L5),
the module still statically imports `visuals.standalone` (the pin
re-layers the composer, it does not remove the composition), both
legs still run through the same FakeRegistry drive as
`tests/test_visuals_standalone.py`'s
`test_brain_tools_register_and_round_trip` against an isolated
`NM_HOME` (status `ok True` with the `codegraph` module present,
bridge idle, limits uncapped; profile action `ok True, target
"live"` for a termux profile), and the tools registry still loads
the module dynamically by dotted name (`registry.py:3537`
`"visuals_standalone"`, via `registry.py:3452`).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `86a3f900`
  (`~/workspace/cap-sweep-scratch/s125/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (19 tests → 20 tests)

| test | before (base `86a3f900`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 21 violations | FAIL — **19 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_visuals_standalone_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 17 tests | PASS | PASS |

Before: 17 passed / 2 failed. After: 18 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 2
deleted visuals_standalone lines —
`tools/visuals_standalone.py:22`, `tools/visuals_standalone.py:23`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 19 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 232 tests → 233)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 232 | 233 (+1 new test) |
| passed / failed / skipped | 228 / 3 / 1 | **229 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched module (1 file)

`test_visuals_standalone.py` (imports
`nomorals.tools.visuals_standalone` and
`nomorals.visuals.standalone`) — the only test file that imports
either module.

| | before | after |
|---|---|---|
| collected | 16 | 16 |
| passed / failed / skipped | **16 / 0 / 0** | **16 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 16/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.visuals_standalone` 5, `nomorals.tools` 4,
`nomorals.visuals.standalone` 5, `nomorals.visuals` 5.
`MODULE_PINS`: 141.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `visuals_status()` → ok True, `codegraph` in modules, bridge
  `running_ports []`, limits `capped []` — the `:23` leg still
  runs.
- `visuals_action(action="profile", spec={"kind": "scene",
  "objects": []}, profile_kind="termux")` → ok True, `target
  "live"` — the `:22` leg still runs.
- `register` attaches both tools (`visuals_action`,
  `visuals_status`).
- Full probe script: `~/workspace/cap-sweep-scratch/s125/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5 and `MODULE_PINS` 140 → 141).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–124 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s125/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s125/tmp`.

- Exit code: **0**, single attempt, ~244 s (~4.1 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 87.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–124.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s125/doctor.log`.

## Leftovers

### Remaining violations: 19 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/visuals_standalone` subgroup is 2/2
closed. The remaining 14 L4 → L5 lines, grouped for the next slices
(from the after-list, measured — matches slice 124's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| `community/economy_jobs.py` | 2 | Small importer group. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: the `economy_jobs` 2-line group — one importer,
two organs, one decision, the same shape as this slice — then the
12 singletons.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 19 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the visuals_standalone pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_visuals_standalone_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 140 → 141 (both mentions).
- `docs/CAPS_SWEEP_SLICE125.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s125/` —
  `upward_violations_before.txt` (21, base),
  `upward_violations_after.txt` (19),
  `neighbours_before.txt` / `neighbours_before.xml` (232: 228/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (233: 229/3/1),
  `owntests_before.txt` / `owntests_before.xml` (16, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (16, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin visuals_standalone 21 -> 19, 0 added; B
  visuals.standalone alone 21 -> 30, +11; C target + its L5 imports
  21 -> 28, +9),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (19 tests: 17/2),
  `layering_after.txt` / `layering_after.xml` (20 tests: 18/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `86a3f900` used for the fail-on-base
  check of the new test).
