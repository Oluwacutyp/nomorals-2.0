# Caps sweep — slice 119: the tools/craft.py subgroup (4 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–118
worked them down to **41**, all class (b). This slice resolves the
`tools/craft.py` subgroup — all 4 of its lines, all against the one
target organ `nomorals.craft` — by pinning the composed tool module
at L5, the T1.6 shape (slice 116 stream pin, slice 117 finance pin,
slice 118 core_surfaces pin). The violation count drops 41 → **37**.
No production file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
32 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s119`, base `17ab3f19` (slice 118
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s119/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s119/upward_violations_before.txt`):
   **41 unique lines** (42 lines in the file: one header line). The 4
   craft lines are at `:19`, `:33`, `:41`, `:101` — the same
   violations slice 109/116 listed, line numbers confirmed at base
   (they were not recorded per-line in the slice 116 table).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Simulated the pin in memory against the FULL violation list
   before editing (`simulate.py`, the slice-112–118 shape):
   41 → 37, exactly the 4 craft lines removed, 0 added.
4. Tested the pin-the-targets-down alternative the same way
   (`simulate_chain.py`): the straight chain ADDS 15 new violations
   — it fails mechanically, not just on role (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 4 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/craft.py:19` | `nomorals.craft.temporary` | `CompetenceGrantStore` (in `_stores`) |
| 2 | `tools/craft.py:33` | `nomorals.craft` | `capability_status`, `coverage_report`, `render_board`, `render_capability_status`, `render_coverage`, `render_intake` (in `register`) |
| 3 | `tools/craft.py:41` | `nomorals.craft.run` | `CraftRunError`, `compose_for_goal`, `run_goal` (in `register`) |
| 4 | `tools/craft.py:101` | `nomorals.craft.coverage` | `coverage_report as _cr` (in `craft`, `intake` action) |

## Per-line decisions, with evidence

All four lines are one decision — they are all legs of the same
`craft` tool, the cooperative board surface (`/craft`, `nm craft`).
Per line:

### Line 1 (`:19`, `CompetenceGrantStore`, `_stores`) — PIN

The store helper builds the tool's two stores: the skill library
(`skills.filebook`, L4) and the competence-grant store from the
craft organ. The grant store is the organ's temporary-grant model
(defined only in `craft/temporary.py`); the `status` action's whole
job is to report a field's claim as a live pack, a temporary grant
with expiry + benchmark, or unmade with the reason — that report
runs through the grant store. There is no lower-layer home for it.

### Line 2 (`:33`, the `craft` package import) — PIN

The import brings in the organ's whole public surface
(`coverage_report`, `render_board`, `render_coverage`,
`capability_status`, `render_capability_status`, `render_intake`)
and every one of those names is load-bearing: board/coverage run
through `coverage_report` + the renderers, status through
`capability_status` + its renderer, intake through `render_intake`.
There is no lower-layer home for any of them — they ARE the craft
organ. Moving them down would be moving the organ.

### Line 3 (`:41`, `compose_for_goal` + `run_goal`, `CraftRunError`) — PIN

The intake action composes the plan through `compose_for_goal` and
the run action executes it through `run_goal` — the two composition
verbs of the organ, defined only in `craft/run.py`. The tool's
headline action (`run`: compose a goal's plan and open its contracts
through the delegation seam onto a real mission) exists only to
drive them. A genuine composition call, not a mechanical reach.

### Line 4 (`:101`, `coverage_report as _cr`, intake action) — PIN

The intake action re-reports coverage after composing the plan
(the `domains` count in its reply) — the same composition shape as
the board/coverage legs, one function down. `coverage_report` is
the organ's measured-state function (defined only in
`craft/coverage.py`).

### The composer pin — `tools/craft` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it "the craft cooperative board for Devon herself", and the tool exists only to drive the L5 craft organ across its five actions (board/coverage/status/intake/run). Without that composition the tool has no job. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:13`), `skills.filebook` (L4, `:20`), `craft.temporary` (L5, `:19`), `craft` (L5, `:33`), `craft.run` (L5, `:41`), `craft.coverage` (L5, `:101`) — everything except the craft organ is ≤ L4. |
| Static importers (`min_importer` — none) | **Zero production static importers**, per the test's own scan (diagnose.txt) and a tree-wide grep: the tools registry loads it dynamically by dotted name (`registry.py:3628` — `"craft"`), and the `nm craft` CLI (`cmdline/commands/craft.py`) imports the craft organ directly (`...craft`, `...craft.run`, `...craft.temporary`), never the tool. The only importers anywhere are tests (`tests/test_craft_webgames_standalone.py:248` imports the module to check the registry). So 5 <= 5 <= (no importer) satisfies the pin rule. |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

### The pin-the-targets-down alternative — TESTED, REJECTED

The chain-down was simulated against the full list, not just
asserted away (slice 118's lesson: always simulate the full list):

| Simulation | Result |
|---|---|
| Straight chain: the craft organ (package prefix + `coverage`/`temporary`/`run`) → L4 (`simulate_chain.py`) | 41 → **52**: the 4 craft lines removed, but **15 NEW violations added** — `craft/composer.py:42–44` (imports `agents`, `agents.delegation`, `agents.manifests`), `craft/coverage.py:49–50` (`agents.delegation`, `agents.role_contracts`), `craft/graph.py:48–50` (`agents.delegation`, `agents.manifests`, `agents.run_ticket`), `craft/pilots.py:64–68` (`agents.delegation`, `agents.manifests`, `agents.role_contracts`, `health.interventions`), `craft/run.py:21–22` (`agents.delegation`, `missions.mission`), `craft/temporary.py:60` (`agents.delegation`). The chain fails mechanically: the organ composes the L5 delegation/mission/health organs, so pinning it to L4 strands every one of those imports. An extended chain would have to re-layer `agents`/`missions`/`health` too — re-layering three more organs to fix 4 lines, mis-stating what all of them are. |

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `craft.coverage` | 5 (`agents.delegation` `:49`, `agents.role_contracts` `:50`, `craft.composer`/`levels`/`seed`/`temporary`) | 4 (tools/craft) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. Only pinnable as a chain after `agents.delegation`/`role_contracts` pin down — which is the rejected re-layering. |
| `craft.temporary` | 5 (`agents.delegation` `:60`, `craft.levels`/`pilots`) | 4 (tools/craft) | Same: no pin works alone. Its other importers are L5 (`agents/partner/runtime_system` `:6182`) and L7 (`cmdline/commands/craft` `:23`). |
| `craft.run` | 5 (`agents.delegation` `:21`, `missions.mission` `:22`, `craft.composer`/`coverage`) | 4 (tools/craft) | Same: no pin works alone. Its other importers are L5 (`agents/partner/runtime_system` `:6798`) and L7 (`cmdline/commands/craft` `:45`). |
| `craft` (package) | 5 (re-export surface over the submodules) | 4 (tools/craft) | The `:33` line attributes to the package; pinning the package down is the LAYERS change in the chain above — and via the longest-prefix rule it drags every submodule to L4, which is what adds the 15 violations. |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed names ARE the
  organ (`coverage_report`, `compose_for_goal`, `run_goal`,
  `CompetenceGrantStore`, the renderers, `capability_status`).
  There is no lower-layer home for any of them; moving them is
  moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide, the names are defined only in the L5
  craft modules).
- **Inject the organ into the tool.** Rejected: the tool is invoked
  by the tools registry by dotted name; there is no L5 caller in
  the registry path to inject from. Threading the clients through
  the registry would move the L5 import into the L4 registry (a new
  violation there). The slice-112 `frame=` precedent does not
  transfer: the framer had exactly one L5 production caller; here
  there is none on the chat-tool path. (The L5 partner runtime and
  the L7 CLI import the organ directly — they are the callers that
  would inject, and they already sit above the module, which is
  what the pin states.)
- **Split the module** (move the `craft` tool into a new L5 module,
  leaving nothing at L4 — the whole file is the one tool).
  Rejected as vacuous: the file is a single tool with a single
  `register`; there is nothing to leave behind at L4, so a split
  would be a rename for the same outcome as one pin.
- **Pin `tools/craft` below L5.** Fails on its own imports
  (`max_imported` 5 via the craft organ).
- **Re-pin any other module.** No other pin was changed; the
  remaining 37 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.craft` → 5, in the T1.6 agent-composition block after `tools.core_surfaces`); new `test_tools_craft_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 133 → 134 (both mentions). |
| `docs/CAPS_SWEEP_SLICE119.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 133 → 134 entries; `KNOWN_VIOLATIONS` stays 21
pairs; `KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity
noticed, not fixed (out of scope): the `craft/__init__.py` relative
imports resolve to phantom `nomorals.craft.__init__.*` targets in
the diagnose script's importer scan (the same quirk slices 116/118
recorded for `stream`/`context`) — the test's own `scan_layering`
handles `__init__` correctly and the package stays L5, untouched.

### The new test

`TestLayering.test_tools_craft_composition_pin` asserts the
composition contract: the pin value (`tools.craft` 5, the craft
organ still L5, the `tools` package still L4), the module still
statically imports the craft package + temporary + run + coverage
(the pin re-layers the composer, it does not remove the
composition), all four read-only legs still run (board, coverage,
status, intake — driven through a minimal fake registry, since the
craft tool function is a closure inside `register(registry)`; the
run leg is not exercised because it creates a real mission and
opens contracts), and the `nm craft` CLI still does NOT import the
tool while still importing the organ.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `17ab3f19`
  (`~/workspace/cap-sweep-scratch/s119/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).
- **No probe corrections needed**: the probe script's assertions
  (board/coverage/status/intake shapes) were verified against the
  real behaviour before the test was written — board returns 16
  domains on fresh stores, status answers "no claim stands for
  this field" for `python`, intake returns a plan + 16 domains.

## Before / after

### `tests/test_layering.py` (12 tests → 13 tests)

| test | before (base `17ab3f19`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 41 violations | FAIL — **37 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_craft_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 10 tests | PASS | PASS |

Before: 10 passed / 2 failed. After: 11 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted craft lines — `:19` (temporary), `:33` (craft), `:41`
(run), `:101` (coverage) — and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 37 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 225 tests → 226)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 225 | 226 (+1 new test) |
| passed / failed / skipped | 221 / 3 / 1 | **222 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +1 passed is the new test. The slots flake
(`test_fresh_table_bets_and_spins_in_one_command`) did **not**
reproduce in either run this slice (it failed in slice 116's
before-run and passed alone at base), so no flake proof was needed.
No new failure was introduced.

### Own test files of the touched modules (4 files, junitxml)

`test_craft_surface.py`, `test_craft_webgames_standalone.py`
(imports `nomorals.tools.craft`), `test_d2223_stage_a.py`,
`test_d2223_stage_b.py` — the craft-organ surface suites plus the
file that imports the tool module.

| | before | after |
|---|---|---|
| collected | 100 | 100 |
| passed / failed / skipped | **100 / 0 / 0** | **100 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 100/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.craft` 5, `nomorals.craft` 5,
`nomorals.craft.coverage` 5, `nomorals.craft.temporary` 5,
`nomorals.craft.run` 5, `nomorals.tools` 4. `MODULE_PINS`: 134.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `craft(action="board")` → board text + 16 domains — the `:33`
  `coverage_report`/`render_board` leg still runs.
- `craft(action="coverage")` → coverage text — the `:33`
  `render_coverage` leg still runs.
- `craft(action="status", field="python")` → "no claim stands for
  this field" — the `:19` `CompetenceGrantStore` + `:33`
  `capability_status` legs still run.
- `craft(action="intake", goal="ship the build pipeline")` → plan
  + 16 domains — the `:41` `compose_for_goal` + `:101`
  `coverage_report` legs still run.
- `craft(action="frobnicate")` → the unknown-action error.
- The registry still loads `nomorals.tools.craft` by dotted name
  (`import_module(...).register is register`).
- Full probe script: `~/workspace/cap-sweep-scratch/s119/probes.py`
  (no probe corrections needed).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–118 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s119/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s119/tmp`.

- Exit code: **0**, single attempt, ~255 s (~4.2 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 89.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–118.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s119/doctor.log`.

## Leftovers

### Remaining violations: 37 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The tools/craft subgroup is 4/4 closed. The
remaining 32 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 118's grouping):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/sync.py` | 4 | One organ (`sync` ×3 + `sync.jobs` ×1) — same shape. |
| `tools/federated_search.py` | 4 | Four organs (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) — less coherent; split by organ or take per-organ. |
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 4-line single-organ groups (`sync`)
— one importer, one organ, one decision, the same shape as this
slice and slice 116 — then `tools/federated_search.py` ×4,
`tools/power.py` ×3, `agents.notifier` ×3.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 37 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the craft pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_craft_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 133 → 134 (both mentions).
- `docs/CAPS_SWEEP_SLICE119.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s119/` —
  `upward_violations_before.txt` (41, base),
  `upward_violations_after.txt` (37),
  `neighbours_before.txt` / `neighbours_before.xml` (225: 221/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (226: 222/3/1),
  `owntests_before.txt` / `owntests_before.xml` (100, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (100, 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate.py` / `simulate_out.txt` (pre-edit full-scan simulation:
  41 → 37, exactly the 4 lines removed, 0 added),
  `simulate_chain.py` / `simulate_chain_out.txt` (straight chain-down:
  41 → 52, 4 removed, 15 added — fails mechanically),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_after.txt` / `layering_after.xml` (13 tests: 11/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `17ab3f19` used for the fail-on-base
  check of the new test).
