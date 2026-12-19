# Caps sweep — slice 122: the tools/power.py subgroup (3 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–121
worked them down to **29**, all class (b). This slice resolves the
`tools/power.py` subgroup — all 3 of its lines, against the one
target organ `nomorals.power` (`config`, `jobs`, `monitor`) — by
pinning the composed tool module at L5, the T1.6 shape (slice 116
stream pin, slice 117 finance pin, slice 118 core_surfaces pin,
slice 119 craft pin, slice 120 sync pin, slice 121 federated_search
pin). The violation count drops 29 → **26**. No production file was
changed: the fix is one pin adjudication in `tests/test_layering.py`
(plus one-number consequences in `ARCHITECTURE.md`). No other debt
group was touched (not the other 21 L4 → L5 lines, nor the 5
`cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s122`, base `242c97ef` (slice 121
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s122/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s122/upward_violations_before.txt`):
   **29 unique lines** (30 lines in the file: one header line). The 3
   power lines are at `:33`, `:34`, `:35` — the same violations slice
   109/116 listed, line numbers confirmed at base (they were not
   recorded per-line in the slice 116 table).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER LINE, as the task required — and found all
   three legs are genuine composition, not mechanical reaches (see
   below), so one pin covers all three.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–121
   shape): 29 → 26, exactly the 3 power lines removed, 0 added.
5. Tested the pin-the-targets-down alternative the same way
   (`simulate_all.py`, scenarios B/C/D1–D3): every variant that
   fixes more than one leg fails mechanically (see below); the one
   mechanically clean variant fixes only one leg and is rejected
   on role.
6. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 3 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/power.py:33` | `nomorals.power.config` | `power_config`, `scheduler_kwargs` (in `status` / `scheduler` / `enqueue`) |
| 2 | `tools/power.py:34` | `nomorals.power.jobs` | `run_power_tick_once`, `shared_scheduler` (in `tick` / every scheduler action) |
| 3 | `tools/power.py:35` | `nomorals.power.monitor` | `PowerMonitor` (in `status`) |

Note on the shape: unlike the sync/craft/federated_search slices,
these are TOP-LEVEL imports, not lazy ones — the tool module imports
all three power modules at `:33`–`:35` and drives them from every
action. The module's own docstring states the relationship outright:
"A thin surface over :mod:`nomorals.power`".

## Per-line decisions, with evidence

### Line 1 (`:33`, `power_config` / `scheduler_kwargs`, the config leg) — PIN

`status` and `scheduler` both attach `power_config()` to their
reply, and `enqueue` reads `scheduler_kwargs()` for the default
`max_deferrals`. Both names are defined only in
`power/config.py:78` / `:112` (tree-wide grep: no other module
defines or re-exports them, and no lower-layer module consumes
them). The probe's status/scheduler replies both carry a `config`
key, which proves the leg runs. There is no lower-layer home for
the organ's knob registry — it IS the organ's config.

### Line 2 (`:34`, `run_power_tick_once` / `shared_scheduler`, the jobs leg) — PIN

`tick` is `run_power_tick_once()` itself, and every scheduler
action (`scheduler`, `enqueue`, `poll`, `complete`, `fail`,
`deferred`, `ledger`) runs through `shared_scheduler()`. Both
names are defined only in `power/jobs.py:143` / `:94`. The probe
drives the full enqueue/poll/complete round-trip, deferred,
ledger and the tick against a fresh DB — every leg returns `ok`.
There is no lower-layer home for the power-aware scheduler or its
tick — they are the organ's job surface.

### Line 3 (`:35`, `PowerMonitor`, the monitor leg) — PIN

`status` constructs `PowerMonitor()` and reports its live
battery/thermal/degradation state plus the deferral flags. The
class is defined only in `power/monitor.py:429` (the same-name
candidates do not apply: `cmdline/commands/power.py:49` imports
this same `PowerMonitor` from the organ — it is the organ's class,
not a lower-layer substitute). The probe's status reply carries
`degradation_level == 0` (fail-open, no sampler in this cell),
which proves the leg constructed and ran. There is no lower-layer
home for the monitor.

### The split question — asked per leg, answered the same way

Each leg was checked for a mechanical reach (a lower-layer name
reached through an L5 module) versus genuine composition. The
verdict is the same for all three, on the same evidence: each
consumed name is defined ONLY in its L5 power module, each leg is
the tool's reason to exist for that action (the live monitor
report, the scheduler queue, the tick), and no leg has a
lower-layer home to re-point at or move down to. The one pin is
therefore the honest fix for all three lines — a split fix would
be three different spellings of the same wrong move (see the chain
simulations: every target-down variant that fixes more than one
leg adds violations).

### The composer pin — `tools/power` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it "a thin surface over nomorals.power", and the tool exists only to drive the L5 power organ across its nine actions (status/scheduler/enqueue/poll/complete/fail/deferred/ledger/tick). Without that composition the module has no job. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:32`), `power.config` (L5, `:33`), `power.jobs` (L5, `:34`), `power.monitor` (L5, `:35`) — everything except the power organ is L1. |
| Static importers (`min_importer` 5) | **Two production static importers, both at or above L5** — the first composition pin in slices 116–122 with any static importers at all (stream/sync/craft/federated_search had none): `agents/partner/runtime_hardware_mesh.py` (L5, `:628`, lazy `power_sync` import inside the `/powerplan` chat handler) and `cmdline/commands/power.py` (L7, `:79`, lazy `power_sync` import inside `_power_scheduler` for `nm power scheduler`). The tools registry also loads it dynamically by dotted name (`registry.py:3549` — `"power"`). So 5 <= 5 <= 5 satisfies the pin rule exactly. |
| Pin rule | 5 <= 5 <= 5 ✓ (bounded above by the L5 runtime-hardware-mesh importer, not by infinity). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

### The pin-the-targets-down alternative — TESTED, REJECTED (mechanically, except one leg)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, seven
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin `tools/power` → L5 (the fix) | 29 → **26**: the 3 power lines removed, **0 added** ✓ |
| B. Chain: the 3 target modules → L4 (`power.config`, `power.jobs`, `power.monitor`) | 29 → **30**: 3 removed, **4 ADDED** — `power/jobs.py` strands its `power.telemetry` (`:175`), `os.resources` (`:204`) and `power.scheduler` (`:35`) imports, `power/monitor.py` strands `power.telemetry` (`:38`). |
| C. Chain: the organ package → L4 (`power` — the full re-layering) | 29 → **27**: 3 removed, **1 ADDED** — `power/jobs.py:204` still imports `os.resources` (L5). Net −2, but it adds a new violation and re-layers the whole organ to fix 3 lines. |
| D1. Single: `power.config` → L4 | 29 → **28**: 1 removed, **0 added** — mechanically clean. |
| D2. Single: `power.jobs` → L4 | 29 → **33**: 1 removed, **5 added** (its own `power.config`/`monitor`/`scheduler`/`telemetry` + `os.resources` imports). |
| D3. Single: `power.monitor` → L4 | 29 → **29**: 1 removed, **1 added** (`power.telemetry` `:38`). |

D1 is the one mechanically clean chain variant in this subgroup —
and it is rejected on role, not mechanics (the slice-120 sync
shape, in miniature): `power.config` is a stdlib+L1 leaf
(`max_imported` 1, only `core.limits`), so pinning it down strands
nothing — but it fixes exactly one of the three lines, and the
other two legs still need the composer pin. A D1 + tool-pin
combination would be two pins for the same 29 → 26 outcome the
single composer pin already makes, while splitting one leaf out of
a declared L5 organ (`LAYERS`: "power/: battery/thermal-aware
scheduling. L5 organ; wraps os.resources and storage.queue,
reaches only downward") for no gain. The config module stays with
its organ; the single pin covers its line. (Slice 119's lesson
holds for B/D2/D3 — the chain adds more than it removes — and
unlike slice 120's sync chain, the full-organ chain C is not even
mechanically clean here, because `power/jobs` reaches the L5
`os.resources` organ.)

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `power.config` | 1 (`core.limits` `:106`) | 4 (tools/power `:33`) | Pinnable alone (D1, clean) — but fixes 1 leg only; rejected on role, see above. Its other importer is L5 (`power/jobs` `:33`). |
| `power.jobs` | 5 (`power.config` `:33`, `power.monitor` `:34`, `power.scheduler` `:35`, `power.telemetry` `:175`, `os.resources` `:204`, `storage.db` L2) | 4 (tools/power `:34`) | No pin works alone: `max_imported` 5 > `min_importer` 4. Its other importers are L5 (`agents/partner/runtime` `:5533`, `tools/autonomy` `:1863`). |
| `power.monitor` | 5 (`power.telemetry` `:38`, core L1) | 4 (tools/power `:35`) | No pin works alone: `max_imported` 5 > `min_importer` 4. Its other importers are L5 (`autonomy/power_aware` `:30`, `power/jobs` `:34`, `power/scheduler` `:68`). |
| `power` (package) | 5 (re-export surface over the submodules) | — (no static importer in the diagnose scan) | Stays L5; the `:33`–`:35` lines attribute to the submodules, not the package. |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed names ARE the
  organ (`power_config`/`scheduler_kwargs`, `shared_scheduler`/
  `run_power_tick_once`, `PowerMonitor`). There is no lower-layer
  home for any of them; moving them is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide, each name is defined only in its L5
  power module — see the per-line evidence; the `nm power` CLI's
  `PowerMonitor` import is the same organ class, not a substitute).
- **Inject the organ into the tool.** Rejected: the tool is invoked
  by the tools registry by dotted name; there is no L5 caller in
  the registry path to inject from. Threading the monitor/scheduler
  through the registry would move the L5 import into the L4
  registry (a new violation there). The slice-112 `frame=`
  precedent does not transfer: the framer had exactly one L5
  production caller; here the L5 callers (the partner runtime
  handler, `tools/autonomy`) import the organ directly, not the
  tool — they are the callers that would inject, and they already
  sit above the module, which is what the pin states. (The two
  static importers of the tool import only its `power_sync` entry
  point lazily, from above — they do not inject the organ into it.)
- **Split the module** (move the `power` tool into a new L5 module,
  leaving nothing at L4 — the whole file is the one tool).
  Rejected as vacuous: the file is a single tool with a single
  `register` (the `power` tool over the nine actions); there is
  nothing to leave behind at L4, so a split would be a rename for
  the same outcome as one pin.
- **Pin `tools/power` below L5.** Fails on its own imports
  (`max_imported` 5 via the power organ).
- **Re-pin any other module.** No other pin was changed; the
  remaining 26 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.power` → 5, in the T1.6 agent-composition block after `tools.federated_search`); new `test_tools_power_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 136 → 137 (both mentions). |
| `docs/CAPS_SWEEP_SLICE122.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 136 → 137 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity
noticed, not fixed (out of scope): the `power/__init__.py`
relative imports resolve to phantom `nomorals.power.__init__.*`
targets in the diagnose script's importer scan (the same quirk
slices 116/118/119/120/121 recorded for `stream`/`context`/
`craft`/`sync`/`search`) — the test's own `scan_layering`
handles `__init__` correctly and the package stays L5, untouched.

### The new test

`TestLayering.test_tools_power_composition_pin` asserts the
composition contract: the pin value (`tools.power` 5, the three
power modules still L5, the `power` package still L5, the `tools`
package still L4), the module still statically imports all three
L5 targets (the pin re-layers the composer, it does not remove
the composition), every leg still runs through the same
FakeRegistry drive as
`tests/test_hardware_mesh_standalone.py`'s
`test_power_tool_status_scheduler_enqueue_poll` against an
isolated `NM_HOME` (status fail-open with no sampler,
`degradation_level == 0`; scheduler stats with all-zero pending;
an enqueue/poll/complete round-trip; deferred, ledger, the tick,
the unknown-action error), and — unlike the earlier composition
pins — that the tool's two static importers are exactly the L5
partner runtime-hardware-mesh handler and the L7 `nm power` CLI,
both of which also import the organ directly.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `242c97ef`
  (`~/workspace/cap-sweep-scratch/s122/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (15 tests → 16 tests)

| test | before (base `242c97ef`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 29 violations | FAIL — **26 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_power_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 13 tests | PASS | PASS |

Before: 13 passed / 2 failed. After: 14 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 3
deleted power lines — `:33` (power.config), `:34` (power.jobs),
`:35` (power.monitor) — and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 26 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 228 tests → 229)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 228 | 229 (+1 new test) |
| passed / failed / skipped | 224 / 3 / 1 | **225 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched modules (8 files, junitxml)

`test_power.py`, `test_power_command_seal.py`,
`test_power_default.py`, `test_power_lease_fencing.py`,
`test_power_monitor_failures.py`, `test_power_scheduler_failures.py`,
`test_power_sweep.py`, `test_hardware_mesh_standalone.py` (imports
`nomorals.tools.power`) — the power-organ suites plus the file
that imports the tool module.

| | before | after |
|---|---|---|
| collected | 150 | 150 |
| passed / failed / skipped | **149 / 1 / 0** | **149 / 1 / 0 — identical** |

The 1 failure is pre-existing and unrelated to this slice:
`test_power_default.py::TestPowerDefaultOn::test_default_on_auto_activates`
(`agents/power.py` owner-seal power mode audit on a `FakeDB` with
no `insert` — a different module from `tools/power.py`). It fails
in the combined before-run, alone at base, and in the file alone
at base, and identically after — a stable pre-existing failure,
not a flake and not a slice effect. (A pin-only change touches no
production code, so no behaviour could have moved them; the
identical 149/1/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.power` 5, `nomorals.power.config` 5,
`nomorals.power.jobs` 5, `nomorals.power.monitor` 5,
`nomorals.power` 5, `nomorals.tools` 4. `MODULE_PINS`: 137.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `power(action="status")` → ok, `degradation_level` 0 (fail-open,
  no sampler), `config` present — the `:35` + `:33` legs still run.
- `power(action="scheduler")` → ok, pending all zero, `config`
  present — the `:33` + `:34` legs still run.
- `enqueue` → ok with a job id; `poll` claims it; `complete`
  finishes it; scheduler pending back to all zero — the `:34` leg
  still runs.
- `deferred` → ok; `ledger` → ok with `energy` + `budgets`;
  `tick` → ok — the `:34` leg still runs.
- `power(action="frobnicate")` → the unknown-action error.
- The registry still loads `nomorals.tools.power` by dotted name
  (`import_module(...).register is register`).
- Full probe script: `~/workspace/cap-sweep-scratch/s122/probes.py`
  (before/after outputs identical except the expected layer 4 → 5,
  `MODULE_PINS` 136 → 137, and the random enqueue job id).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–121 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s122/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s122/tmp`.

- Exit code: **0**, single attempt, ~260 s (~4.3 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 88.5GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–121.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s122/doctor.log`.

## Leftovers

### Remaining violations: 26 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The tools/power subgroup is 3/3 closed. The
remaining 21 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 121's grouping minus this
subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: the 3-line `agents.notifier` group (one target
organ from two importers — a new shape: the pin decision spans two
importer modules), then the 2-line groups and the 12 singletons.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 26 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the power pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)
- `test_power_default.py::TestPowerDefaultOn::test_default_on_auto_activates`
  fails at base (see the own-tests section above) — the owner-seal
  power-mode audit on a `FakeDB` without `insert`, in
  `agents/power.py`, a different module from this slice's
  `tools/power.py`. Needs a fix of its own, outside the layering
  sweep.

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_power_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 136 → 137 (both mentions).
- `docs/CAPS_SWEEP_SLICE122.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s122/` —
  `upward_violations_before.txt` (29, base),
  `upward_violations_after.txt` (26),
  `neighbours_before.txt` / `neighbours_before.xml` (228: 224/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (229: 225/3/1),
  `owntests_before.txt` / `owntests_before.xml` (150, 1 pre-existing
  failure), `owntests_after.txt` / `owntests_after.xml` (150,
  identical 1 failure),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin 29 -> 26, 0 added; B 3-module chain 29 -> 30,
  +4; C organ chain 29 -> 27, +1; D1 config alone 29 -> 28, 0 added
  — rejected on role; D2 jobs alone 29 -> 33, +5; D3 monitor alone
  29 -> 29, +1),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_after.txt` / `layering_after.xml` (16 tests: 14/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `242c97ef` used for the fail-on-base
  check of the new test).
