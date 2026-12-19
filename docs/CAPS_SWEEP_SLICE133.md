# Caps sweep — slice 133: the tools/health_standalone singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–132
worked them down to **11**, all class (b). This slice resolves the
`tools/health_standalone.py` subgroup — its single line, against
the target `nomorals.health.service` — by pinning the importer at
L5 as a genuine composition surface, in the T1.6 shape (slices
116–129, 131–132). The violation count drops 11 → **10**. Unlike
slice 130's packs line, this importer has NO static importer at
all, so the pin rule holds cleanly here — the slice-130 warning
was checked first and does not bite. No other debt group was
touched (not the other 5 L4 → L5 singletons, nor the 5
`cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s133`, base `2f31d887` (slice
132 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s133/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s133/upward_violations_before.txt`):
   **11 unique lines**. The 1 health_standalone line is at
   `tools/health_standalone.py:22` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5 health
   organ, with no static importer below L5 — the T1.6 pin. The
   target-down chain was simulated the same way and rejected on
   mechanics.
4. Simulated all four candidate fixes against the FULL violation
   list before editing (`simulate_all.py`,
   `simulate_all_out.txt` — one script, four scenarios, each
   applied in memory on `MODULE_PINS`/`LAYERS` and reverted).
5. Implemented the pin, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/health_standalone.py:22` | `nomorals.health.service` | `ACTIONS`, `health_action` |

The import is at module top level (`:22`), so it is a real
violation under the test's scan, not a lazy-import artifact.

## Decision, with evidence

### The line (`:22`, the health brain tool) — PIN THE IMPORTER L5

The `health` tool is the health brain tool — "Devon's health organ
for the brain" (its own docstring) — over the L5 health organ's
service: every one of its 24 actions runs the same `health_action`
control chat (`health/service.py:198`) over the owner-scoped
timeline, and its description is built from the service's `ACTIONS`
(`health/service.py:31`). The service names it as one of its three
declared surfaces ("Surfaces sharing this layer: ... brain:
`nomorals.tools.health_standalone` (the `health` tool)",
`health/service.py:9-15`) beside chat (`/health`) and the CLI
(`nm health`), which both import the service directly. That is
what the tool IS, not a mechanical reach.

### The importer — `tools/health_standalone` pins L5

| Fact | Evidence |
|---|---|
| Role | A brain tool surface over the L5 health organ (see above). Same shape as `tools/codews` (slice 131, a tool surface over an L5 organ with no static importer at all) and `tools/commitments_standalone` (slice 132, a tool surface over an L3 organ plus an L5 leg): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | `core.policy` `:21` (L1) + `health.service` `:22` (L5). Nothing else. |
| Static importers (`min_importer` — none) | NONE. The tools registry loads it dynamically by dotted name (`registry.py:3656 "health_standalone"`), and the `nm health` CLI imports the health service directly, never the tool. So 5 <= 5 <= (no importer) satisfies the pin rule. |
| Pin rule | 5 <= 5 <= (no importer) ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `health/service`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, the service has no static importer below L5. |

### The target organ — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `health/service` (L5) | 5 (ten L5 health/* legs: limits, timeline, coach, failures, expose, nutrition, form, interventions, patterns, previsit) | 4 — this module, `:22` (the only one below L5; the others are `agents/partner/runtime_memory` L5, `health/expose` L5, `cmdline/commands/health` L7) | **Stays L5: pinning it down FAILS MECHANICALLY** (11 → 35 at L4, +25, scenario B — it strands all ten of its L5 legs; the extended chain still adds 6, 11 → 16, scenario C). It is the health organ's one action surface for chat, CLI and brain (its own docstring): the control chat every surface shares. Re-layering it as L4 foundation would mis-state the organ that owns the health engines. |
| `health` (package, L5) | 5 (its own submodules) | none | Stays L5; the organ package. |
| `cmdline/commands/health` (L7) | 5 (`health.service` `:47`, lazy inside `_cmd_health`) | 7 (`cmdline/dispatch`, `cmdline/parser`) | Stays L7; the CLI that consumes the service directly. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Unlike slices 116–131, this slice is bounded by
MECHANICS, not just role (like slice 132): the chain-down
scenarios fail on the numbers as well as on role.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/health_standalone`) | 11 → **10**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer at all, and the pin also repairs health/service's own pin rule. |
| B. Chain: the health service → L4 (`MODULE_PINS` entry) | 11 → **35**: 1 removed, **25 added** — FAILS MECHANICALLY (all ten L5 health/* legs arrive: timeline ×4, coach ×4, failures ×3, expose ×6, limits, nutrition, form, interventions, patterns, previsit ×3), and role-wrong (the service is the organ's shared action surface, not L4 foundation). |
| C. Chain: health service → L4 + its ten L5 health legs → L4 | 11 → **16**: 1 removed, **6 added** — FAILS MECHANICALLY (coach and patterns reach `agents.morning_briefing` L5; expose and form reach `health.challenges`/`health.drift`/`health.training` L5), and role-wrong (it re-layers the whole organ's engine layer). |
| D. Chain: importer → L5 + health service → L4 | 11 → **35**: 1 removed, **25 added** — FAILS MECHANICALLY (same as B; the service leg of the pair is the same mis-statement). Redundant with A anyway. |

- **Move the consumed piece down.** Rejected: the consumed names
  ARE the organ's core API (the 24-action tuple + the control
  chat that routes every action to the engines), not a small
  data/helper leaf like slice 130's tutorial chain. Moving them
  down would mean moving the whole service, which is scenario B
  under another name.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  each consumed name is defined only in the L5 service
  (`ACTIONS` at `health/service.py:31`, `health_action` at
  `:198`). Re-pointing at the service's engine submodules would
  still be L5 — the same violation, split across the engines —
  and would break the "one action surface for chat, CLI and
  brain" contract.
- **Inject the service via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `health` works for every registry caller (the registry
  loads it by dotted name with no per-caller wiring), and an
  injected service would still be the L5 service — the import
  would move, not disappear.
- **Pin `tools/health_standalone` below L5.** Fails on its own
  imports (`max_imported` 5 via the `:22` leg — L5 is the only pin
  that covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 10 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.health_standalone` → 5, after `nomorals.tools.commitments_standalone`); new `test_tools_health_standalone_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 148 → 149 (both mentions). |
| `docs/CAPS_SWEEP_SLICE133.md` | This doc. |

`MODULE_PINS` goes 148 → 149 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test.

### The new test

`TestLayering.test_tools_health_standalone_composition_pin`
asserts the pin contract: the pin values
(`tools/health_standalone` 5, `tools` still 4,
`health.service` still 5, `health` still 5), the module still
statically imports the health service (the pin re-layers the
composer, it does not remove the composition), the `:22` leg
still runs — the tool registers on a registry and answers
caps/log through `health_action` (the same drive as
`tests/test_health_standalone.py`'s
`test_brain_tool_registers_and_runs`, with `NM_HEALTH_DB`
pointed at a scratch DB so the log leg never touches the real
`~/.nomorals/health/timeline.db`) — and an unknown action fails
honestly with the full `ACTIONS` set (driven directly through
`health_action`, as `test_service_unknown_action_honest` does,
because the registry maps the tool's `ok=False` dict to
`out.ok False`; the registry-level honest failure is asserted
too), and the tool has NO production static importer at all
(computed with the test's own scan functions over
`iter_modules`, not assumed: empty importer list), while the
registry still loads it dynamically by dotted name
(`registry.py:3656 "health_standalone"`, with the census
comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `2f31d887`
  (`~/workspace/cap-sweep-scratch/s133/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`). Re-verified with
  the final test file after the SIM117 fix below.
- **First-draft fix**: the new test first asserted
  `out.ok` True for the unknown-action registry call; the registry
  maps a tool's `ok=False` dict to `out.ok False` ("the tool
  reported failure", value None), so that leg is now driven
  directly through `health_action` with the registry-level
  honest failure asserted separately. No production behaviour
  was at issue — the test's assumption was wrong, not the tool.
- **Ruff fix**: the first draft nested two `with` statements
  (`TemporaryDirectory` + `mock.patch.dict`), which ruff flags
  as SIM117; they are now one combined `with`. The
  layering/neighbour after-runs were re-run whole against the
  final tree after this fix, so the numbers below are for the
  committed code.

## Before / after

### `tests/test_layering.py` (27 tests → 28 tests)

| test | before (base `2f31d887`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 11 violations | FAIL — **10 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_health_standalone_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 25 tests | PASS | PASS |

Before: 25 passed / 2 failed. After: 26 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted health_standalone line —
`tools/health_standalone.py:22 (L4) imports nomorals.health.service (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 10 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 240 tests → 241)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 240 | 241 (+1 new test) |
| passed / failed / skipped | 236 / 3 / 1 | **237 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced. The after-run
was re-run whole against the final tree after the SIM117 test
fix, with identical counts.

### Own test file of the touched module (1 file)

`test_health_standalone.py` (health tool + service).

| | before | after |
|---|---|---|
| collected | 18 | 18 |
| passed / failed / skipped | **18 / 0 / 0** | **18 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same service —
and the identical 18/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.health_standalone` 5, `nomorals.tools` 4,
`nomorals.health.service` 5, `nomorals.health` 5.
`MODULE_PINS`: 149. Violations: 10.
Full probe: `~/workspace/cap-sweep-scratch/s133/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–132
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +32 from the pin comment, SIM102 +132 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice). (The first draft of the new test added a
  SIM117, fixed by combining the two `with` statements — see
  above — so the final after-count matches the before-count.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s133/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s133/tmp`.

- Exit code: **0**, single attempt, ~304 s (~5.1 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 85.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–132.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s133/doctor.log`.

## Leftovers

### Remaining violations: 10 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/health_standalone` subgroup is 1/1
closed. The remaining 5 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 132's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 5 singletons | 1 each | `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 5 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice's chain was bounded by MECHANICS as well as role
(scenarios B/C/D all fail on the numbers: 11 → 35 / 16 / 35) —
like slice 132, unlike slices 116–131, where the chain was
mechanically clean and only role-rejected. The slice-130 warning
still stands as the first check: a module with an L4 static
importer cannot be pinned up — this slice's importer had none
at all, so it did not bite.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 10 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the health_standalone pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_health_standalone_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 148 → 149 (both mentions).
- `docs/CAPS_SWEEP_SLICE133.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s133/` —
  `upward_violations_before.txt` (11, base),
  `upward_violations_after.txt` (10),
  `neighbours_before.txt` / `neighbours_before.xml` (240: 236/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (241: 237/3/1,
  re-run whole against the final tree),
  `owntests_before.txt` / `owntests_before.xml` (18, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (18, identical
  0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin health_standalone 11 -> 10, 0 added, accepted;
  B service -> L4 11 -> 35, +25, mechanically rejected; C service +
  its L5 legs -> L4 11 -> 16, +6, mechanically rejected; D both
  11 -> 35, +25, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof, re-verified
  with the final test file),
  `layering_before.txt` / `layering_before.xml` (27 tests: 25/2),
  `layering_after.txt` / `layering_after.xml` (28 tests: 26/2,
  re-run whole against the final tree),
  `doctor.log` (exit 0, single attempt, ~304 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `2f31d887`
  used for the fail-on-base check of the new test).
