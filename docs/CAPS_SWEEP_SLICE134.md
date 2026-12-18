# Caps sweep — slice 134: the tools/integrations singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–133
worked them down to **10**, all class (b). This slice resolves the
`tools/integrations.py` subgroup — its single line, against the
target `nomorals.integrations` (the `expose` submodule, per slice
129's leftovers) — by pinning the importer at L5 as a genuine
composition surface, in the T1.6 shape (slices 116–129, 131–133).
The violation count drops 10 → **9**. Unlike slice 130's packs
line, this importer has NO static importer at all, so the pin rule
holds cleanly here — the slice-130 warning was checked first and
does not bite. No other debt group was touched (not the other 4
L4 → L5 singletons, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s134`, base `1506979b` (slice
133 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s134/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s134/upward_violations_before.txt`):
   **10 unique lines**. The 1 integrations line is at
   `tools/integrations.py:27` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5
   integrations organ, with no static importer below L5 — the T1.6
   pin. The target-down chain was simulated the same way and
   rejected on mechanics.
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
| 1 | `tools/integrations.py:27` | `nomorals.integrations` | `expose` |

The import is function-level — inside `_sections()` (`:27`), not
at module top level — but the test's scan walks the whole AST
(`ast.walk` in `imported_nomorals`), so it is a real violation
under the scan, not a lazy-import artifact. The scan attributes
the leg to the integrations *package* (`from ..integrations
import expose` resolves to target `nomorals.integrations`), not
to the `expose` submodule — which matters for the rejected
chain below (scenario B does not even remove the line).

## Decision, with evidence

### The line (`:27`, the integrations brain tool) — PIN THE IMPORTER L5

The `integrations` tool is the integrations brain tool —
"Devon's own handle on the integrations package" (its own
docstring) — over the L5 integrations organ: its two tools
(`integration_list` / `integration_status`) both run
`_sections()`, which delegates every live section to
`integrations.expose` (the one canonical descriptor layer,
`tools/integrations.py:27`) — the email/calendar/smart-home
descriptors over the organ's backends, plus the honest static
sections (twin/shopping/routines/voice/market/payments). That
is what the tool IS, not a mechanical reach.

### The importer — `tools/integrations` pins L5

| Fact | Evidence |
|---|---|
| Role | A brain tool surface over the L5 integrations organ (see above). Same shape as `tools/health_standalone` (slice 133, a tool surface over an L5 organ with no static importer at all) and `tools/codews` (slice 131): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | `core.logging_setup` `:18` (L1) + `integrations` `:27` (L5). Nothing else. |
| Static importers (`min_importer` — none) | NONE. The tools registry loads it dynamically by dotted name (`registry.py:3558 "integrations"`), and the `nm integrations` CLI imports the integrations package directly, never the tool. So 5 <= 5 <= (no importer) satisfies the pin rule. |
| Pin rule | 5 <= 5 <= (no importer) ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `integrations`' (the package) own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, the package has no static importer below L5. |

### The target organ — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `integrations/expose` (L5) | 5 (ten lazy L5 legs: email_integration, calendar_integration, payment_integration, smarthome_integration, digital_twin, naija_shopping, shopping_integration, routines ×3) | 5 — `agents/planner` `:928` (the only one) | **Stays L5: pinning it down FAILS MECHANICALLY** (10 → 20 at L4, +10, scenario B — it strands all ten of its L5 legs; and it does not even remove the `:27` line, which the scan attributes to the package, not to expose). It is the organ's one canonical descriptor layer ("thin wrappers, no rebuilds", its own docstring): every descriptor delegates to an existing integrations module. Re-layering it as L4 foundation would mis-state the organ that owns the backends. |
| `integrations` (package, L5) | 5 (its own submodules; the diagnose script's `__init__` report shows phantom `__init__.` targets — the slice-116 artifact, discarded, not relied on) | none | Stays L5; the organ package. |
| `tools/registry` (L4) | 4 (core L1, storage L2, tools L4, music L4) | 4 (community/registry, skills/*, tools/*) | Stays L4; the registry that loads the tool dynamically by dotted name. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Like slices 132–133, this slice is bounded by
MECHANICS as well as role: the chain-down scenarios fail on the
numbers as well as on role.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/integrations`) | 10 → **9**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer at all, and the pin also repairs the integrations package's own pin rule. |
| B. Chain: the expose submodule → L4 (`MODULE_PINS` entry) | 10 → **20**: 0 removed, **10 added** — FAILS MECHANICALLY (all ten L5 integrations/* legs arrive: email_integration, calendar_integration, payment_integration, smarthome_integration, digital_twin, naija_shopping, shopping_integration, routines ×3), and it does not even remove the `:27` line — the scan attributes that leg to the integrations package, not to expose. Role-wrong too (expose is the organ's canonical descriptor layer, not L4 foundation). |
| C. Chain: the whole integrations package → L4 (`MODULE_PINS` entry, longest-prefix) | 10 → **14**: 1 removed, **5 added** — FAILS MECHANICALLY (expose → naija_shopping L5, mqtt_client → connectors.limits L5, naija_deals → naija_shopping L5, routines → triggers.models L5 ×2), and role-wrong (it re-layers the whole organ's engine layer). |
| D. Chain: importer → L5 + expose → L4 | 10 → **19**: 1 removed, **10 added** — FAILS MECHANICALLY (same as B; the expose leg of the pair is the same mis-statement). Redundant with A anyway. |

- **Re-point at the `expose` submodule.** Rejected — slice 109's
  finding, confirmed by the diagnose: `expose` is L5
  (`max_imported` 5), so `from ..integrations.expose import ...`
  would still be an L4 → L5 violation, the same line with a
  different target. A re-point alone is NOT the fix.
- **Move the consumed piece down.** Rejected: the consumed names
  ARE the organ's descriptor API (`describe_email_backends` /
  `describe_calendar_backends` / `describe_smart_home_backends`),
  each delegating to an L5 integration module — not a small
  data/helper leaf like slice 130's tutorial chain. Moving them
  down would mean moving expose, which is scenario B under
  another name.
- **Inject the service via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `integration_list` / `integration_status` work for every
  registry caller (the registry loads it by dotted name with no
  per-caller wiring), and an injected expose would still be the
  L5 expose — the import would move, not disappear.
- **Pin `tools/integrations` below L5.** Fails on its own
  imports (`max_imported` 5 via the `:27` leg — L5 is the only pin
  that covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 9 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.integrations` → 5, after `nomorals.tools.health_standalone`); new `test_tools_integrations_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 149 → 150 (both mentions). |
| `docs/CAPS_SWEEP_SLICE134.md` | This doc. |

`MODULE_PINS` goes 149 → 150 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test.

### The new test

`TestLayering.test_tools_integrations_composition_pin`
asserts the pin contract: the pin values
(`tools/integrations` 5, `tools` still 4,
`integrations` still 5, `integrations.expose` still 5), the
module still statically imports `nomorals.integrations` (the pin
re-layers the composer, it does not remove the composition — with
the note that the scan attributes the leg to the package, not to
the submodule), the `:27` leg still runs — the tool registers on
a registry and answers the index plus the email section through
expose (the same drive as
`tests/test_connectors_standalone.py`'s
`test_integration_list_and_status`: 9 sections, email backends
`{gmail_api, imap}`) — and an unknown section fails honestly
("unknown integration", the registry surfacing the tool's
`ok=False` dict as a failed outcome), and the tool has NO
production static importer at all (computed with the test's own
scan functions over `iter_modules`, not assumed), while the
registry still loads it dynamically by dotted name
(`registry.py:3558 "integrations"`, with the census comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `1506979b`
  (`~/workspace/cap-sweep-scratch/s134/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`).

## Before / after

### `tests/test_layering.py` (28 tests → 29 tests)

| test | before (base `1506979b`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 10 violations | FAIL — **9 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_integrations_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 26 tests | PASS | PASS |

Before: 26 passed / 2 failed. After: 27 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted integrations line —
`tools/integrations.py:27 (L4) imports nomorals.integrations (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 9 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 241 tests → 242)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 241 | 242 (+1 new test) |
| passed / failed / skipped | 237 / 3 / 1 | **238 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test file of the touched module (1 file)

`test_connectors_standalone.py` (integrations brain tools + CLI).

| | before | after |
|---|---|---|
| collected | 45 | 45 |
| passed / failed / skipped | **45 / 0 / 0** | **45 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same expose —
and the identical 45/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.integrations` 5, `nomorals.tools` 4,
`nomorals.integrations` 5, `nomorals.integrations.expose` 5.
`MODULE_PINS`: 150. Violations: 9.
Full probe: `~/workspace/cap-sweep-scratch/s134/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–133
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +33 from the pin comment, SIM102 +132 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s134/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s134/tmp`.

- Exit code: **0**, single attempt, ~239 s (~4.0 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 85.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–133.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s134/doctor.log`.

## Leftovers

### Remaining violations: 9 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/integrations` subgroup is 1/1
closed. The remaining 4 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 133's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 4 singletons | 1 each | `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 4 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice's chain was bounded by MECHANICS as well as role
(scenarios B/C/D all fail on the numbers: 10 → 20 / 14 / 19) —
like slices 132–133, unlike slices 116–131, where the chain was
mechanically clean and only role-rejected. The slice-130 warning
still stands as the first check: a module with an L4 static
importer cannot be pinned up — this slice's importer had none
at all, so it did not bite. One more note for the next slice:
scenario B here did not even remove the line (the scan
attributes `from ..integrations import expose` to the package,
not the submodule) — when a line's target is a package, check
where the scan attributes it before simulating a submodule
chain.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 9 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the integrations pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_integrations_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 149 → 150 (both mentions).
- `docs/CAPS_SWEEP_SLICE134.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s134/` —
  `upward_violations_before.txt` (10, base),
  `upward_violations_after.txt` (9),
  `neighbours_before.txt` / `neighbours_before.xml` (241: 237/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (242: 238/3/1),
  `owntests_before.txt` / `owntests_before.xml` (45, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (45, identical
  0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/integrations 10 -> 9, 0 added, accepted;
  B expose -> L4 10 -> 20, +10, mechanically rejected — and removes
  nothing; C integrations package -> L4 10 -> 14, +5, mechanically
  rejected; D both 10 -> 19, +10, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (28 tests: 26/2),
  `layering_after.txt` / `layering_after.xml` (29 tests: 27/2),
  `doctor.log` (exit 0, single attempt, ~239 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `1506979b`
  used for the fail-on-base check of the new test).
