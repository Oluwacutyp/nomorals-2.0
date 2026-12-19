# Caps sweep — slice 118: the tools/core_surfaces.py subgroup (4 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–117
worked them down to **45**, all class (b). This slice resolves the
`tools/core_surfaces.py` subgroup — all 4 of its lines, all against
the one target organ `nomorals.context` — by pinning the composed
tool module at L5, the T1.6 shape (slice 116 stream pin, slice 117
finance pin). The violation count drops 45 → **41**. No production
file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
36 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s118`, base `1c895df0` (slice 117
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s118/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s118/upward_violations_before.txt`):
   **45 unique lines** (46 lines in the file: one header line). The 4
   core_surfaces lines are at `:508`, `:538`, `:539`, `:551` — the
   same violations slice 109/116 listed, line numbers unchanged.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Simulated the pin in memory against the FULL violation list
   before editing (`simulate.py`, the slice-112–117 shape):
   45 → 41, exactly the 4 core_surfaces lines removed, 0 added.
4. Tested the pin-the-targets-down alternative the same way, twice
   (`simulate_chain.py`, `simulate_chain2.py`): the straight chain
   ADDS 2 new violations; the extended chain is mechanically possible
   but re-layers the whole organ — rejected on role, with the numbers
   (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 4 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/core_surfaces.py:508` | `nomorals.context` | `BUDGET_PROFILES`, `ContextBudget`, `ContextEngine`, `WasteDetector`, `audit_prefix_stability` (in `context_data`, top of function) |
| 2 | `tools/core_surfaces.py:538` | `nomorals.context.sections` | `Section` (in `context_data`, `waste` action) |
| 3 | `tools/core_surfaces.py:539` | `nomorals.context.engine` | `BuiltContext` (in `context_data`, `waste` action) |
| 4 | `tools/core_surfaces.py:551` | `nomorals.context.sections` | `Section` (in `context_data`, `cache` action) |

## Per-line decisions, with evidence

All four lines are one decision — they are all legs of the same
`context_data` function, the data builder behind the `context_engine`
brain tool (`/context`, `nm context`). Per line:

### Line 1 (`:508`, the `context` package import) — PIN

The import brings in the organ's whole public surface
(`BUDGET_PROFILES`, `ContextBudget`, `ContextEngine`,
`WasteDetector`, `audit_prefix_stability`) and every one of those
names is load-bearing: budget/preview/build/compact run through
`ContextBudget`/`ContextEngine`, waste through `WasteDetector`,
cache through `audit_prefix_stability`. There is no lower-layer home
for any of them — they ARE the context organ. Moving them down would
be moving the organ. Re-pointing at the submodules would not help
either: the same names live in the L5 submodules (`budget`, `engine`,
`waste`, `cache`), so the violation would relocate, not disappear.

### Lines 2–3 (`:538`/`:539`, `Section` + `BuiltContext`, waste action) — PIN

The waste action builds a real `Section` and a real `BuiltContext`
and runs the real `WasteDetector` over them — a genuine composition
call, not a mechanical reach: the action's entire job is to drive
the organ's waste analysis over caller-supplied text. `Section` is
the organ's section model (defined only in `context/sections.py`),
`BuiltContext` its built-context model (defined only in
`context/engine.py`).

### Line 4 (`:551`, `Section`, cache action) — PIN

The cache action builds a `Section` and runs the organ's
`audit_prefix_stability` over it — the same composition shape as
the waste leg, one line down.

### The composer pin — `tools/core_surfaces` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it the "Core / context / meta surfaces" — Devon inspecting her own foundations — and the `context_engine` tool exists only to drive the L5 context organ across its six actions (budget/preview/build/waste/cache/compact). Without that composition the tool has no job. |
| Own imports (`max_imported` 5) | `core.limits` (L1, `:37`/`:437`), `core.config` (L1, `:461`, lazy), `media.caps` (L4, `:447`, lazy), `meta.expose_dormant` (L2, `:573`, lazy), `core.policy` (L1, `:746`, lazy) — everything except the context organ is ≤ L4. |
| Static importers (`min_importer` 5) | Exactly two, per the test's own scan: `agents/partner/runtime_meta.py` (L5, `:4449`/`:4517`/`:4532` — it imports `core_data`, `context_data` and `organs_data` for the partner runtime's meta surface) and `cmdline/commands/core_surfaces.py` (L7, `:24`/`:63` — the `nm core` / `nm context` CLI). The tools registry loads it dynamically by dotted name (`registry.py:3599`), never by static import. |
| Pin rule | 5 <= 5 <= 5 ✓ (tight, like slice 117's `standalone` 5 <= 5 <= 5). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

### The pin-the-targets-down alternative — TESTED, REJECTED

The chain-down was simulated against the full list, not just
asserted away (slice 116 verified its stream chain mechanically
possible and rejected it on role; here the chain fails harder):

| Simulation | Result |
|---|---|
| Straight chain: `sections`/`budget`/`cache`/`compress`/`waste`/`snapshots` → L1, `engine` → L4, `context` package → L4 (`simulate_chain.py`) | 45 → **43**: the 4 core_surfaces lines removed, but **2 NEW violations added** — `context/snapshots.py:22` and `context/waste.py:27` import `context.engine` (L4) from L1. The chain fails mechanically: pinning `engine` to L4 strands its own organ siblings at L1. |
| Extended chain: as above, but `waste`/`snapshots` → L4 too (`simulate_chain2.py`) | 45 → 41, 0 added — mechanically possible. Rejected on role + minimality: **7 pins + a `LAYERS` entry change across 8 modules** to fix 4 lines, re-layering the whole organ across L1/L4 (`sections`/`budget`/`cache`/`compress` L1, `waste`/`snapshots`/`engine` L4, package L4) and splitting the organ's own modules across two layers. The context organ is the brain's token-budgeted context assembly layer, consumed by the L5 partner brain (`agents/partner/brain.py:69` imports `context.sections`); re-layering it as kernel leaves misstates what it is, exactly the rejection slice 116 gave the stream-client chain. |

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `context.sections` | 1 (`core.text` `:24`) | 4 (core_surfaces) | Pinnable 1–4 alone — but it is the organ's section model, not a leaf; pinning it down is the first link of the rejected chain. |
| `context.engine` | 5 (siblings `budget`/`cache`/`compress`/`sections` + `skills.filebook` `:888`) | 4 (core_surfaces) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. Only pinnable as a chain after its siblings pin down (then `max_imported` 4 → L4, via the lazy `skills.filebook` import). |
| `context` (package) | 5 (re-export surface over the submodules) | 4 (core_surfaces) | The `:508` line attributes to the package; pinning the package down is the LAYERS change in the chain above. |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed names ARE the
  organ (`ContextEngine`, `Section`, `BuiltContext`,
  `WasteDetector`, `BUDGET_PROFILES`, `ContextBudget`,
  `audit_prefix_stability`). There is no lower-layer home for any
  of them; moving them is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide, the names are defined only in the L5
  context modules).
- **Inject the engine into the tool.** Rejected: the tool is invoked
  by the tools registry by dotted name; there is no L5 caller in
  the registry path to inject from. Threading the clients through
  the registry would move the L5 import into the L4 registry (a new
  violation there). The slice-112 `frame=` precedent does not
  transfer: the framer had exactly one L5 production caller; here
  there is none on the chat-tool path. (The L5 runtime and the L7
  CLI import the data builders directly — they are the callers that
  would inject, and they already sit above the module, which is
  what the pin states.)
- **Split the module** (move `context_data` + the `context_engine`
  registration into a new L5 module, leaving `core_config`/`organs`
  at L4). Rejected on churn: it would touch the registry listing
  (`registry.py:3599`), the CLI module and `runtime_meta` for the
  same outcome as one pin, and the module's own docstring groups
  the three tools as one self-inspection surface family. The other
  two tools are read-only inspection surfaces consumed by the same
  L5 partner runtime that imports this module, so pinning the file
  — not splitting it — is the honest side; the pin IS the split for
  this module (slice 116's reasoning), and the full-scan simulation
  proves no lower layer gains a new violation from it.
- **Pin `tools/core_surfaces` below L5.** Fails on its own imports
  (`max_imported` 5 via the context organ).
- **Re-pin any other module.** No other pin was changed; the
  remaining 41 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.core_surfaces` → 5, in the T1.6 agent-composition block after `tools.stream`); new `test_tools_core_surfaces_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 132 → 133 (both mentions). |
| `docs/CAPS_SWEEP_SLICE118.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 132 → 133 entries; `KNOWN_VIOLATIONS` stays 21
pairs; `KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity
noticed, not fixed (out of scope): the `context/__init__.py`
relative imports resolve to phantom `nomorals.context.__init__.*`
targets in the diagnose script's importer scan (the same quirk
slices 116/117 recorded for `stream`/`finance`) — the test's own
`scan_layering` handles `__init__` correctly and the package stays
L5, untouched.

### The new test

`TestLayering.test_tools_core_surfaces_composition_pin` asserts the
composition contract: the pin value (`core_surfaces` 5, the context
organ still L5, the `tools` package still L4), the module still
statically imports the context package + sections + engine (the pin
re-layers the composer, it does not remove the composition), all
four context legs still run (budget allocations sum to 1.0, preview
reports total_tokens, waste reports reclaimable_tokens, cache
reports stable), and the static importers are still the L5 partner
runtime and the L7 CLI surface.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `1c895df0`
  (`~/workspace/cap-sweep-scratch/s118/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5).

## Before / after

### `tests/test_layering.py` (11 tests → 12 tests)

| test | before (base `1c895df0`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 45 violations | FAIL — **41 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_core_surfaces_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 9 tests | PASS | PASS |

Before: 9 passed / 2 failed. After: 10 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted core_surfaces lines — `:508` (context), `:538` (sections),
`:539` (engine), `:551` (sections) — and nothing else. No new pair
appears. `test_no_upward_imports` still fails — the remaining 41 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 224 tests → 225)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 224 | 225 (+1 new test) |
| passed / failed / skipped | 220 / 3 / 1 | **221 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +1 passed is the new test. The slots flake
(`test_fresh_table_bets_and_spins_in_one_command`) did **not**
reproduce in either run this slice (it failed in slice 116's
before-run and passed alone at base), so no flake proof was needed.
No new failure was introduced.

### Own test files of the touched modules (11 files, junitxml)

`test_core_surfaces_round.py`, `test_context_engine.py`,
`test_context_budget.py`, `test_context_compress.py`,
`test_context_waste.py`, `test_context_engine_failures.py`,
`test_context_sweep.py`, `test_context_standalone_round.py`,
`test_context_pass56.py`, `test_context_memory.py`,
`test_chat_context.py` — the core_surfaces round suite plus the
context-organ suites.

| | before | after |
|---|---|---|
| collected | 200 | 200 |
| passed / failed / skipped | **200 / 0 / 0** | **200 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 200/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.core_surfaces` 5, `nomorals.context` 5,
`nomorals.context.sections` 5, `nomorals.context.engine` 5,
`nomorals.tools` 4. `MODULE_PINS`: 133.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `context_data("budget")` → ok, allocations sum 1.0 — the `:508`
  `BUDGET_PROFILES`/`ContextBudget` leg still runs.
- `context_data("preview", "hello world " * 50, budget=200)` → ok,
  total_tokens 122 — the `:508` `ContextEngine` leg still runs.
- `context_data("waste", "hello world " * 50)` → ok,
  reclaimable_tokens 0 — the `:538`/`:539` `Section`/`BuiltContext`
  legs still run.
- `context_data("cache", "hello world")` → ok, stable True — the
  `:551` `Section` leg still runs.
- `context_data("compact", ...)` → ok, 2 entries before/after.
- The registry still loads `core_surfaces` by dotted name
  (`core_config`, `context_engine`, `organs` all registered).
- Full probe script: `~/workspace/cap-sweep-scratch/s118/probes.py`
  (no probe corrections needed — the draft test's assertions were
  verified against the probe before the test was written).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–117 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s118/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s118/tmp`.

- Exit code: **0**, single attempt, ~228 s (~3.8 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 89.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–117.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s118/doctor.log`.

## Leftovers

### Remaining violations: 41 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The tools/core_surfaces subgroup is 4/4 closed. The
remaining 36 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 117's grouping):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/craft.py` | 4 | One organ (`craft` + `coverage`/`temporary`/`run`) — same shape. |
| `tools/sync.py` | 4 | One organ (`sync` ×3 + `sync.jobs` ×1) — same shape. |
| `tools/federated_search.py` | 4 | Four organs (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) — less coherent; split by organ or take per-organ. |
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 4-line single-organ groups
(`craft`, `sync`) — each is one importer, one organ, one decision,
the same shape as this slice and slice 116 — then
`tools/federated_search.py` ×4, `tools/power.py` ×3,
`agents.notifier` ×3.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 41 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the core_surfaces pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_core_surfaces_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 132 → 133 (both mentions).
- `docs/CAPS_SWEEP_SLICE118.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s118/` —
  `upward_violations_before.txt` (45, base),
  `upward_violations_after.txt` (41),
  `neighbours_before.txt` / `neighbours_before.xml` (224: 220/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (225: 221/3/1),
  `owntests_before.txt` / `owntests_before.xml` (200, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (200, 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate.py` / `simulate_out.txt` (pre-edit full-scan simulation:
  45 → 41, exactly the 4 lines removed, 0 added),
  `simulate_chain.py` / `simulate_chain_out.txt` (straight chain-down:
  45 → 43, 4 removed, 2 added — fails mechanically),
  `simulate_chain2.py` / `simulate_chain2_out.txt` (extended
  chain-down: 45 → 41, 0 added — mechanically possible, rejected on
  role),
  `dump_violations.py`, `probes.py` / `probes_out.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_draft.txt`, `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `1c895df0` used for the fail-on-base
  check of the new test).
