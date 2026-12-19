# Caps sweep — slice 138: the tools/travel singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–137
worked them down to **6**, all class (b). This slice resolves the
`tools/travel.py` subgroup — its single line, against the target
`nomorals.travel.control` — by pinning the importer at L5 as a
genuine composition surface, in the T1.6 shape (slices 116–129,
131–137). The violation count drops 6 → **5**. This closes the
L4 → L5 group entirely: the remaining 5 violations are all
`cognition/surfaces.py` L3 → L5. Unlike slice 137's shows pin, this
importer has NO static importer at all — not even the L7 CLI, which
reaches the organ directly — so the pin rule holds cleaner still;
the slice-130 warning was checked first and does not bite. No other
debt group was touched (not the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s138`, base `c0eb3e08` (slice
137 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s138/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s138/upward_violations_before.txt`):
   **6 unique lines**. The 1 travel line is at
   `tools/travel.py:52` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5 travel
   organ's unified control, with no static importer at all — the
   T1.6 pin. The target-down chain was simulated the same way and
   rejected on mechanics (and role).
4. Simulated all five candidate fixes against the FULL violation
   list before editing (`simulate_all.py`,
   `simulate_all_out.txt` — one script, five scenarios, each
   applied in memory on `MODULE_PINS`/`LAYERS` and reverted).
5. Implemented the pin, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched modules' own test files.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/travel.py:52` | `nomorals.travel.control` | `control_travel` |

The import is a lazy import inside the `travel` tool function
(`:52`), at the top of the action dispatcher — every action
(`status`, `watch`, `trip`, `visa`, `airports`, `client`, `gtrip`)
builds a tail string and hands it to `control_travel`. The target
is the L5 travel organ's unified control
(`travel/control.py`, `control_travel` over watchers, trips, visa,
airports, white-label clients and group trips, shared by the
console `nm travel` and the brain `travel` tool) — the organ's
front door, not a small helper leaf — so the decision below checks
carefully what the imported name actually is and whether this
module composes that organ or reaches for a helper that belongs
lower.

## Decision, with evidence

### The line (`:52`, the travel dispatcher) — PIN THE IMPORTER L5

The `travel` tool is the travel brain tool — "the whole travel
organ as an agent tool... One tool, action-dispatched, over
:mod:`nomorals.travel.control`: the organ owns watchers, trips,
visa, airports and clients; this module is only the surface"
(its own docstring) — over the L5 travel organ's unified control:
`control_travel` is the single verb set the console and the brain
both drive, and the tool adds nothing to it but the action-shaped
front end (argument validation with `ToolError`, tail building).
That is what the tool IS, not a mechanical reach.

### The importer — `tools/travel` pins L5

| Fact | Evidence |
|---|---|
| Role | The travel brain tool surface over the L5 travel organ (the unified control). Same shape as `tools/flight_track` — the sibling surface over the same organ, already pinned L5 — and as `tools/shows` (slice 137), `tools/health_standalone` (slice 133), `tools/models_provision` (slice 135) and `tools/offline` (slice 136): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | The `:52` control leg (L5) + `core.errors` `:20` (L1, `ToolError`). Nothing else. |
| Static importers (`min_importer` — none) | NONE in production: no module statically imports `nomorals.tools.travel` at all (diagnose's importer list is empty, computed with the test's own `imported_nomorals` over `iter_modules`). The registry loads it dynamically by dotted name (`registry.py:3526 "travel"`), and the `nm travel` CLI reaches the organ directly (`cmdline/commands/travel.py:54` imports `travel.control`, L7) — it never imports the tool. So 5 <= 5 <= (none) satisfies the pin rule, cleaner than shows' 5 <= 5 <= 7. |
| Pin rule | 5 <= 5 <= (no static importer) ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `travel.control`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, the control's lowest static importer is L5 (`agents/partner/runtime_memory.py:1503`, the other being the L7 CLI). |
| Slice-130 check | No L4 static importer exists — no static importer exists at all. The one apparent importer a naive grep finds is a test (`tests/test_i18n_location_travel_standalone.py:437` imports the tool to drive it), not production, and the scan's importer table contains only production modules. The slice-130 failure mode does not bite. |

### The target control — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `travel/control` (L5) | 5 (13 legs: watchers ×4, itinerary ×2, whitelabel ×2, airports ×2, visa, refresh, groups — all L5) | 4 — this module, `:52` (the only one below L5; the others are `agents/partner/runtime_memory` L5 and `cmdline/commands/travel` L7) | **Stays L5: pinning it down is mechanically catastrophic** (6 → 18, +13, scenario B — it strands its 13 L5 organ legs; the extended chain adds 2 more, 6 → 7, scenario C) and role-wrong (the organ's unified front door, pinned L5 with the organ it fronts since the L5 travel organ was mapped, not L4 foundation). |
| `travel/watchers` (L5) | 5 (connectors.registry, agents.notifier — both L5 — plus travel.display L5, storage L2, scheduler L2) | 5 | Stays L5; the price-watcher store the control fronts. Pinning it down with the control adds 2 (scenario C). |
| `travel/itinerary`, `travel/whitelabel`, `travel/airports` (L5) | 5 / 4 / 1 | 5 | Stay L5; the organ leaves the control composes. |
| `tools` (package, L4) | 4 (its own registry) | none | Stays L4; the tools package. Re-layering the whole package at L5 gives 6 → 92, +87 (scenario E). |
| `tools/registry` (L4) | 4 | 4 | Stays L4; the registry that loads the tool dynamically by dotted name. |
| `tools/flight_track` (L5) | 5 (travel.tracking L5) | none | Stays L5; the sibling surface over the same organ, already pinned — the precedent this pin follows. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Like slices 132–137, this slice is bounded by
MECHANICS as well as role: the chain-down scenarios fail on the
numbers, not just on role — though this chain is smaller than
slice 137's autonomy catastrophe (+98), it is still a clear
blow-up, and the extended chain is instructive: moving the whole
travel package down still nets +2.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/travel`) | 6 → **5**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer at all, and the pin also repairs travel.control's own pin rule. |
| B. Chain: the travel control → L4 (`travel/control`) | 6 → **18**: 1 removed, **13 added** — FAILS MECHANICALLY (the control strands its 13 L5 organ legs: watchers ×4, itinerary ×2, whitelabel ×2, airports ×2, visa, refresh, groups), and role-wrong (the organ's front door by design). |
| C. Chain extended: travel.control → L4 + travel package → L4 | 6 → **7**: 1 removed, **2 added** — FAILS MECHANICALLY (the package move clears the control's own legs, but watchers strands 2 of its own: `connectors.registry` and `agents.notifier`, both L5), and role-wrong (the travel organ imports connectors at L5 by design — its own layer comment says so). |
| D. Chain: importer → L5 + travel.control → L4 | 6 → **18**: 1 removed, **13 added** — FAILS MECHANICALLY (same as B; the control leg of the pair is the same mis-statement). Redundant with A anyway. |
| E. Chain: the whole tools package → L5 (`LAYERS` entry) | 6 → **92**: 1 removed, **87 added** — FAILS MECHANICALLY (every L4 importer of an unpinned tools/* module arrives — browser captcha solvers, media downloaders, skills, community/registry — the same +87 shape as slice 137's scenario E, one fewer removal since shows is already pinned). |

- **Move the consumed piece down.** Rejected on mechanics, not
  just role: the consumed name is NOT a small data/helper leaf
  like slice 130's tutorial chain. `control_travel`
  (`travel/control.py:504`) is the organ's front door — the
  unified verb set over watchers, trips, visa, airports,
  white-label clients and group trips, with 13 L5 legs of its own
  — so moving it verbatim into a low-layer leaf strands the same
  13 legs in a new home. Moving the organ down means moving the
  L5 travel organ, which is scenario C under another name (and
  still nets +2).
- **Re-point at a lower-layer home.** No lower-layer home exists:
  `control_travel` is defined only in the L5 travel control
  (`travel/control.py:504`). Re-pointing at the organ leaves
  (watchers, itinerary, ...) would make the tool re-implement
  the dispatch the control already owns — the tool would stop
  being a surface and become a second front door.
- **Inject the control via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `travel` works for every registry caller (the registry
  loads it by dotted name with no per-caller wiring), and the
  `nm travel` CLI calls `control_travel` directly — an injected
  control would move the import to the caller, not remove the
  composition.
- **Pin `tools/travel` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:52` leg — L5 is the only pin that
  covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 5 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.travel` → 5, after `nomorals.tools.shows`); new `test_tools_travel_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 153 → 154 (both mentions). |
| `docs/CAPS_SWEEP_SLICE138.md` | This doc. |

`MODULE_PINS` goes 153 → 154 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test. No stale layer comment
needed fixing in the production module: its docstring claims no
layer (it says the tool is "action-dispatched over
:mod:`nomorals.travel.control`"), and no comment in it describes
it as L4.

### The new test

`TestLayering.test_tools_travel_composition_pin`
asserts the pin contract: the pin values
(`tools/travel` 5, `tools` still 4,
`travel.control` still 5, `travel` still 5), the module
still statically imports `nomorals.travel.control` (the pin
re-layers the composer, it does not remove the composition), the
`:52` leg still runs — on a tmp home the tool reports status (0
watchers, 0 trips, 0 clients, 9053 IATA codes), answers a visa
query (NG → GH, visa_free), lists trips (none yet), adds a watcher
(LOS→LHR 2027-01-15) and lists it, reports the airport table, and
an unknown action raises `ToolError` honestly — and the consumed
control itself runs on the same home, and the registry seam still
attaches the tool and answers through it — and the tool has NO
production static importer (computed with the test's own scan
functions over `iter_modules`, not assumed — with the note that
the registry still loads it dynamically by dotted name
(`registry.py:3526 "travel"`, with the census comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base extraction at `c0eb3e08`
  (`~/workspace/cap-sweep-scratch/s138/base-wt`, via `git archive`,
  the modified test file copied in with only the pin line removed)
  — it FAILS there at the layer assertion (`layer_of_dotted`
  returns 4, not 5: `AssertionError: 4 != 5`, `newtest_base.txt`).

## Before / after

### `tests/test_layering.py` (32 tests → 33 tests)

| test | before (base `c0eb3e08`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 6 violations | FAIL — **5 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_travel_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 30 tests | PASS | PASS |

Before: 30 passed / 2 failed (~329 s). After: 31 passed / 2 failed
(~332 s). The violation diff (sorted lists, before vs after) is
exactly the 1 deleted travel line —
`tools/travel.py:52 (L4) imports nomorals.travel.control (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 5 are
class-(b) debt, reported explicitly, not claimed passing. **The
L4 → L5 group is now fully closed.**

### Neighbours (9 files, 245 tests → 246)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 245 | 246 (+1 new test) |
| passed / failed / skipped | 241 / 3 / 1 | **242 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 collected is the new test (passed). No new failure was
introduced — and no slots flake appeared in either run this
slice. One mode note, honestly reported: `test_16_layering_green`
failed with a `subprocess.TimeoutExpired` (300 s) in BOTH the
before-run and the after-run. That is NOT a regression from this
slice: the layering file already takes ~327 s at base (standalone
before-run: ~329 s, after-run: ~332 s), so the test's 300 s
subprocess timeout is already blown at base — proven by running
`test_16` alone on the pristine base extraction, where it ALSO
times out (`test16_alone_base.txt`, 302 s), and alone after, where
it times out the same way (`test16_alone_after.txt`, 302 s). Same
test, same failing mode, before and after. The timeout margin is
a leftover for a later slice: every new pin test grows the
layering file further past 300 s.

### Own test files of the touched modules (2 files)

`test_i18n_location_travel_standalone.py` (the tool callable
offline, plus the control's watcher verbs) and
`test_travel_sweep.py` (the travel organ the control composes:
watchers, itinerary, display, whitelabel, groups).

| | before | after |
|---|---|---|
| collected | 64 | 64 |
| passed / failed / skipped | **64 / 0 / 0** | **64 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same control —
and the identical 64/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.travel` 5, `nomorals.tools` 4,
`nomorals.travel.control` 5, `nomorals.travel` 5.
`MODULE_PINS`: 154. Violations: 5.
Full probe: `~/workspace/cap-sweep-scratch/s138/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–137
  recorded, at :2038/:2042/:4836), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +25 from the pin comment, SIM102 +146 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s138/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s138/tmp`.

- Exit code: **0**, single attempt, ~236 s (~3.9 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 84.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–137.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s138/doctor.log`.

## Leftovers

### Remaining violations: 5 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/travel` subgroup is 1/1
closed, and with it the whole L4 → L5 group is closed. The
remaining 5 are a single subgroup (from the after-list, measured):

| Next subgroup | Lines | Shape |
|---|---|---|
| `cognition/surfaces.py` L3 → L5 | 5 | `:178` agents.upgrade_queue, `:428` autonomy.weakness, `:477`/`:484` missions.golden, `:491` agents.improvement — the boot-wiring redesign, still needing its own decision (slice 113 leftovers). |

Recommended next: the `cognition/surfaces.py` boot-wiring
redesign — the only violation group left. Note for the next slice:
this slice's chain was bounded by MECHANICS as well as role, and
the extended chain is the instructive one here — moving the
whole travel package down still nets +2 (6 → 7), because the
organ's leaves reach L5 connectors/agents themselves; a
move-down repair has to move the whole organ's dependency web,
not just the front door. The slice-130 warning still stands as
the first check: a module with an L4 static importer cannot be
pinned up — this slice's importer had NO static importer at all,
so it did not bite; but check the `from ...tools import X` shape
first, because those legs attribute to the `tools` package, not to
the module, and a naive grep for the module name overstates the
importer set (here the only grep hit outside the module was a
test file). And: `test_16_layering_green`'s 300 s subprocess
timeout is now blown at base, not just marginal (the layering
file takes ~329 s there) — every further pin test pushes it
further past the timeout, so a later slice should address the
timeout itself (longer timeout, or a faster layering file), not
treat each new TimeoutExpired as a regression.

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 5 class-(b)
  violations are repaired — and its 300 s timeout is now blown at
  base (see above).
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the travel pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_travel_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 153 → 154 (both mentions).
- `docs/CAPS_SWEEP_SLICE138.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s138/` —
  `upward_violations_before.txt` (6, base),
  `upward_violations_after.txt` (5),
  `neighbours_before.txt` / `neighbours_before.xml` (245: 241/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (246: 242/3/1,
  the same 3 failure names),
  `owntests_before.txt` / `owntests_before.xml` (64: 64/0/0),
  `owntests_after.txt` / `owntests_after.xml` (64: 64/0/0, identical),
  `test16_alone_after.txt` / `test16_alone_base.txt` (test_16 times
  out alone both after and on the pristine base — pre-existing
  blown timeout, mode identical),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/travel 6 -> 5, 0 added, accepted;
  B travel.control -> L4 6 -> 18, +13, mechanically rejected;
  C extended chain 6 -> 7, +2, mechanically rejected;
  D both 6 -> 18, +13, mechanically rejected; E tools package
  -> L5 6 -> 92, +87, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (32 tests: 30/2),
  `layering_after.txt` / `layering_after.xml` (33 tests: 31/2),
  `doctor.log` (exit 0, single attempt, ~236 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base extraction at `c0eb3e08`
  via `git archive`, used for the fail-on-base check of the new test
  and the test_16 base-alone proof).
