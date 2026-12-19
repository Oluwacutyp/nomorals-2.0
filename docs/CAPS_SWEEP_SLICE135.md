# Caps sweep — slice 135: the tools/models_provision singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–134
worked them down to **9**, all class (b). This slice resolves the
`tools/models_provision.py` subgroup — its single line, against the
target `nomorals.agents.partner.runtime_meta` — by pinning the
importer at L5 as a genuine composition surface, in the T1.6 shape
(slices 116–129, 131–134). The violation count drops 9 → **8**.
Unlike slice 130's packs line, this importer has NO L4 static
importer at all, so the pin rule holds cleanly here — the slice-130
warning was checked first and does not bite. No other debt group was
touched (not the other 3 L4 → L5 singletons, nor the 5
`cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s135`, base `a7d1012b` (slice
134 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s135/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s135/upward_violations_before.txt`):
   **9 unique lines**. The 1 models_provision line is at
   `tools/models_provision.py:2080` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5
   partner runtime's house provisioner, with no static importer
   below L5 — the T1.6 pin. The target-down chain was simulated
   the same way and rejected on mechanics.
4. Simulated all five candidate fixes against the FULL violation
   list before editing (`simulate_all.py`,
   `simulate_all_out.txt` — one script, five scenarios, each
   applied in memory on `MODULE_PINS`/`LAYERS` and reverted).
5. Implemented the pin, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/models_provision.py:2080` | `nomorals.agents.partner.runtime_meta` | `DevonHouseProvisioner`, `_literary_house`, `_provision_house` |

The import is function-level — inside `_provision_house_entry`
(`:2073`), not at module top level — but the test's scan walks the
whole AST (`ast.walk` in `imported_nomorals`), so it is a real
violation under the scan, not a lazy-import artifact. The target
here is the L5 partner runtime (`agents/partner/runtime_meta.py`,
6,174 lines) — a big composition module, not a small organ leaf —
so the decision below checks carefully what the imported names
actually are and whether this module composes that runtime or
reaches for a helper that belongs lower.

## Decision, with evidence

### The line (`:2080`, the house provision rung) — PIN THE IMPORTER L5

The `models_provision` tool is the /models brain tool — "the ONE
command that covers all of Devon's models" (its own docstring) —
and `_provision_house_entry` is one rung of that composition: the
house actually provisions by assigning the literary house's
personas from answering models, through the partner runtime's
house provisioner. The three imported names are that
provisioner's seam: `_literary_house` builds the house
(`runtime_meta.py:115`, lazily importing `books.literary_house`,
itself L5), `DevonHouseProvisioner` (`:230`) is the adapter from
Devon's provision system to the house (live router chain,
provider-registry specs, Ollama list, verify-before-persist), and
`_provision_house` (`:560`) runs the provision with rollback of
anything unverified. That is what the rung IS — the /models
command composing the L5 partner runtime's house provisioner into
the one command that covers all of Devon's models — not a
mechanical reach for a helper.

### The importer — `tools/models_provision` pins L5

| Fact | Evidence |
|---|---|
| Role | The /models composition surface: one command orchestrating provisioning across the organs (characters, DJ, voice, image, security, accounts — its own inventory docstring) plus the literary house via the partner runtime. Same shape as `tools/health_standalone` (slice 133, a tool surface over an L5 organ) and `tools/integrations` (slice 134): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | Everything else ≤ L4 (audio.pipeline, characters, media, llm.specialists L3, core L1, accounts.provisioning L2, tools.provisioning_registry L4) + the one `:2080` runtime_meta leg (L5). Nothing else. |
| Static importers (`min_importer` 5) | TWO, both ≥ L5: `agents/partner/runtime.py:4875` (L5, `ensure_provisioning_job`) and `cmdline/commands/av.py:183` (L7, `provision_models(["clamav"])`). So 5 <= 5 <= 5 satisfies the pin rule. |
| Pin rule | 5 <= 5 <= 5 ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `runtime_meta`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, runtime_meta has no static importer below L5 (only `agents/partner/runtime.py` at L5). |
| Slice-130 check | `audio/models.py:28` and `cmdline/commands/models.py:420` look like L4 importers (`from ...tools import models_provision as mp`) but are NOT: `imported_nomorals` attributes `from X import Y` to the package `nomorals.tools`, not to the submodule (only `from . import sibling` attributes to siblings) — verified by reading the function and by the diagnose, whose importer list contains only the two above. The tools registry loads the module dynamically by dotted name (`registry.py:3655 "models_provision"`, via `importlib` at `:3452`/`:3668`). No L4 static importer exists, so the slice-130 failure mode does not bite. |

### The target organ — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `agents/partner/runtime_meta` (L5) | 5 (42 L5 legs: approvals, failures, books.literary_house, museum, travel ×3, impossible, visuals ×9, agents.autonomy, partner.chat_modes/chat_targets/style/style_overrides, agents.context/devon/general/reasoning/benchmark/startup_progress, agents.partner.chat_jobs, tools.core_surfaces, plus L4/L3/L2/L1 legs) | 4 — this module, `:2080` (the only one below L5; the other is `agents/partner/runtime` L5) | **Stays L5: pinning it down FAILS MECHANICALLY** (9 → 50 at L4, +42, scenario B — it strands all 42 of its L5 legs; the extended chain still adds 105, 9 → 113, scenario E). It is the partner runtime's meta layer (6,174 lines: verbs, house provisioning, RuntimeMetaMixin) — the organ's composition module, not L4 foundation. |
| `agents/partner` (package, L5) | 5 (its own submodules) | none | Stays L5; the organ package. Re-layering the whole package at L4 gives 9 → 682, +674 (scenario C). |
| `agents/partner/runtime` (L5) | 5 | 5 | Stays L5; the runtime that consumes this tool's `ensure_provisioning_job`. |
| `tools/registry` (L4) | 4 | 4 | Stays L4; the registry that loads the tool dynamically by dotted name. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Like slices 132–134, this slice is bounded by
MECHANICS as well as role: the chain-down scenarios fail on the
numbers as well as on role.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/models_provision`) | 9 → **8**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer below L5, and the pin also repairs runtime_meta's own pin rule. |
| B. Chain: the partner runtime → L4 (`agents.partner.runtime_meta`) | 9 → **50**: 1 removed, **42 added** — FAILS MECHANICALLY (all 42 L5 legs arrive: approvals, failures, books.literary_house, museum, travel ×3, impossible, visuals ×9, agents.autonomy, partner.chat_modes/chat_targets/style/style_overrides, agents.context ×3, agents.devon ×3, agents.general, agents.reasoning, agents.benchmark, agents.startup_progress, agents.partner.chat_jobs ×2, tools.core_surfaces ×3), and role-wrong (runtime_meta is the partner runtime's meta layer, not L4 foundation). |
| C. Chain: the whole agents.partner package → L4 (`MODULE_PINS` entry, longest-prefix) | 9 → **682**: 1 removed, **674 added** — FAILS MECHANICALLY (the whole partner organ re-layered), and role-wrong. |
| D. Chain: importer → L5 + runtime_meta → L4 | 9 → **50**: 1 removed, **42 added** — FAILS MECHANICALLY (same as B; the runtime_meta leg of the pair is the same mis-statement). Redundant with A anyway. |
| E. Chain extended: runtime_meta → L4 + its 30 direct L5 legs → L4 | 9 → **113**: 1 removed, **105 added** — FAILS MECHANICALLY (the legs' own L5 reaches arrive: agents.autonomy → agents.features/partner.mood/persona/relationship, agents.context → games.achievements/console.debug/agents.db_agent/agents.runtime/…, agents.devon → agents.orientation/features/search.engine/…, and more). The chain does not close. |

- **Move the consumed piece down.** Rejected on analysis, not
  just role: the consumed names are NOT a small data/helper leaf
  like slice 130's tutorial chain. `DevonHouseProvisioner` is a
  ~325-line adapter over the live router chain, the provider
  registry and Ollama; `_provision_house` is the verify-before-
  persist provision with rollback; `_literary_house` lazily
  imports `books.literary_house` (L5) — so any moved-down leaf
  containing it still reaches L5, and moving the adapter alone
  would leave models_provision importing `_literary_house` from
  runtime_meta — the line remains. Moving the piece down would
  mean moving the house construction too, which is the L5 books
  organ. The rung genuinely composes an L5 organ.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  each consumed name is defined only in the L5 runtime_meta
  (`_literary_house` at `:115`, `DevonHouseProvisioner` at `:230`,
  `_provision_house` at `:560`). Re-pointing at
  `books.literary_house` directly would still be L5 — the same
  violation, with the provisioner seam bypassed.
- **Inject the service via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `/models` provisions the house for every registry caller
  (the registry loads it by dotted name with no per-caller
  wiring), and the house-provision seam is already patchable in
  tests as `runtime_meta._literary_house` (runtime_meta's own
  docstring). Rewiring the dispatch to inject a provisioner
  would move the import to the caller, not remove the
  composition — and would change a tested seam for no
  functional gain.
- **Pin `tools/models_provision` below L5.** Fails on its own
  imports (`max_imported` 5 via the `:2080` leg — L5 is the only pin
  that covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 8 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.models_provision` → 5, after `nomorals.tools.integrations`); new `test_tools_models_provision_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 150 → 151 (both mentions). |
| `docs/CAPS_SWEEP_SLICE135.md` | This doc. |

`MODULE_PINS` goes 150 → 151 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test. No stale layer comment
needed fixing in the production module: its docstring claims no
layer (it says "the ONE command that covers all of Devon's
models"), and no comment in it describes it as L4.

### The new test

`TestLayering.test_tools_models_provision_composition_pin`
asserts the pin contract: the pin values
(`tools/models_provision` 5, `tools` still 4,
`agents.partner.runtime_meta` still 5, `agents.partner` still 5,
`agents.partner.runtime` 5, `cmdline/commands/av` 7), the module
still statically imports `nomorals.agents.partner.runtime_meta`
(the pin re-layers the composer, it does not remove the
composition), the `:2080` leg still runs — `_provision_house_entry`
provisions a fake house through the runtime's provisioner seam
(the three names patched on the runtime_meta module, since the
import is function-level: fake house + fake adapter with `notes`
+ fake `_provision_house` reporting 2/2 roles verified → the
tool reports "house provisioned: 2/2 roles verified", status
installed) — and a failing house fails honestly ("house provision
failed: no house here", status failed, never a fake roster), and
the tool's only production static importers are exactly
`agents.partner.runtime` (L5) and `cmdline.commands.av` (L7)
(computed with the test's own scan functions over
`iter_modules`, not assumed — with the note that
`audio/models.py:28` and `cmdline/commands/models.py:420` import
the `tools` package, not this module), while the registry still
loads it dynamically by dotted name (`registry.py:3655
"models_provision"`, with the census comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `a7d1012b`
  (`~/workspace/cap-sweep-scratch/s135/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`).

## Before / after

### `tests/test_layering.py` (29 tests → 30 tests)

| test | before (base `a7d1012b`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 9 violations | FAIL — **8 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_models_provision_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 27 tests | PASS | PASS |

Before: 27 passed / 2 failed. After: 28 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted models_provision line —
`tools/models_provision.py:2080 (L4) imports nomorals.agents.partner.runtime_meta (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 8 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 242 tests → 243)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 242 | 243 (+1 new test) |
| passed / failed / skipped | 238 / 3 / 1 | **239 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test file of the touched module (1 file)

`test_models_provision.py` (the /models tool).

| | before | after |
|---|---|---|
| collected | 28 | 28 |
| passed / failed / skipped | **28 / 0 / 0** | **28 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same runtime
— and the identical 28/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.models_provision` 5, `nomorals.tools` 4,
`nomorals.agents.partner.runtime_meta` 5,
`nomorals.agents.partner` 5, `nomorals.agents.partner.runtime` 5,
`nomorals.cmdline.commands.av` 7.
`MODULE_PINS`: 151. Violations: 8.
Full probe: `~/workspace/cap-sweep-scratch/s135/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–134
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +36 from the pin comment, SIM102 +146 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s135/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s135/tmp`.

- Exit code: **0**, single attempt, ~247 s (~4.1 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 84.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–134.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s135/doctor.log`.

## Leftovers

### Remaining violations: 8 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/models_provision` subgroup is 1/1
closed. The remaining 3 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 134's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 3 singletons | 1 each | `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 3 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice's chain was bounded by MECHANICS as well as role
(scenarios B/C/D/E all fail on the numbers: 9 → 50 / 682 / 50 /
113) — like slices 132–134, unlike slices 116–131, where the
chain was mechanically clean and only role-rejected. The slice-130
warning still stands as the first check: a module with an L4
static importer cannot be pinned up — this slice's importer had
none at all (its two static importers are L5 and L7), so it did
not bite; but check the `from ...tools import X` shape first,
because those legs attribute to the `tools` package, not to the
module, and a naive grep for the module name overstates the
importer set. One more note for the next slice: the extended
chain (scenario E) was run here and still added 105 — when the
target is a big composition module, the chain does not close
even one rung out.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 8 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the models_provision pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_models_provision_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 150 → 151 (both mentions).
- `docs/CAPS_SWEEP_SLICE135.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s135/` —
  `upward_violations_before.txt` (9, base),
  `upward_violations_after.txt` (8),
  `neighbours_before.txt` / `neighbours_before.xml` (242: 238/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (243: 239/3/1),
  `owntests_before.txt` / `owntests_before.xml` (28, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (28, identical
  0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/models_provision 9 -> 8, 0 added, accepted;
  B runtime_meta -> L4 9 -> 50, +42, mechanically rejected;
  C agents.partner package -> L4 9 -> 682, +674, mechanically
  rejected; D both 9 -> 50, +42, mechanically rejected;
  E extended chain 9 -> 113, +105, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (29 tests: 27/2),
  `layering_after.txt` / `layering_after.xml` (30 tests: 28/2),
  `doctor.log` (exit 0, single attempt, ~247 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `a7d1012b`
  used for the fail-on-base check of the new test).
