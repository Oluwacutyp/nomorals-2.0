# Caps sweep — slice 127: the tools/devon_os subgroup (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–126
worked them down to **17**, all class (b). This slice resolves the
`tools/devon_os.py` subgroup — its single line, against the target
`os.snapshots` — by pinning the composed importer module at L5, the
T1.6 shape (slice 116 stream pin, slice 117 finance pin, slice 118
core_surfaces pin, slice 119 craft pin, slice 120 sync pin, slice
121 federated_search pin, slice 122 power pin, slice 123 legal/tools
+ identity_standalone pins, slice 124 ta pin, slice 125
visuals_standalone pin, slice 126 economy_jobs pin). The violation
count drops 17 → **16**. No production file was changed: the fix is
one pin adjudication in `tests/test_layering.py` (plus one-number
consequences in `ARCHITECTURE.md`). No other debt group was touched
(not the other 11 L4 → L5 lines, nor the 5 `cognition/surfaces.py`
L3 → L5 boot-wiring items); `test_dynamic_imports_are_frozen` (6
dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s127`, base `71582e10` (slice
126 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s127/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s127/upward_violations_before.txt`):
   **17 unique lines** (18 lines in the file: one header line). The
   1 devon_os line is at `tools/devon_os.py:52` — the same violation
   slice 109/116 listed, line number confirmed at base (`:49` in
   slice 109's table shifted to `:52` through the slices 109/114
   edits, as slice 116's doc notes).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the leg is genuine composition, not a mechanical reach, so the
   pin covers it. The target-down alternative was simulated the
   same way and is mechanically clean yet rejected on role — the
   slice-120/122 lesson at single-leg scale.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–126
   shape): 17 → 16, exactly the 1 devon_os line removed, 0 added.
   The target-down alternatives were simulated the same way (see
   below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/devon_os.py:52` | `nomorals.os.snapshots` | `SnapshotManager` (lazy import inside `_snapshot_manager`) |

Note on the shape: the `:52` leg is a lazy import inside the
`_snapshot_manager` helper, called by the `snapshots` and `snapshot`
actions. The test's scan walks the whole AST, so laziness does not
exempt the leg — and it should not: the layering rule is about the
dependency, not the import site. The pin states the dependency's
level either way. The module's other kernel leg is NOT a violation:
slice 114 moved `live_kernel`/`register_live_kernel` down to
`nomorals/core/live_kernel.py` (L1), so `tools/devon_os.py:27`
imports the holder, not `os.kernel` (L6).

## Decision, with evidence

### The line (`:52`, SnapshotManager) — PIN, genuine composition

`devon_os` exists only as the brain tool surface over the os control
plane: its own docstring says so ("A thin surface over
:mod:`nomorals.os` — the organ owns kernel lifecycle/supervision,
the service registry, health monitoring, sessions, snapshots and
resources; the tool only routes arguments and shapes the reply"),
and the tools registry lists it the same way (`registry.py:3548`:
"L6 kernel, services, health, snapshots"). Four of its six actions
(status/services/health/resources) read the live kernel through the
L1 holder; the other two (snapshots/snapshot) list and create
snapshots through `SnapshotManager` — the organ's snapshot entry
point, defined only in `os/snapshots.py:234` (tree-wide grep: no
other module defines it), and there is no lower-layer home for it.
The probe drives the leg: with no live kernel and an isolated HOME,
`snapshots` returns `ok True, live_kernel False, count 0`, `snapshot`
creates one labelled `probe`, and a second `snapshots` lists
`count 1` — proving the lazy import executed (an import failure
would surface as `ok False` from `devon_os_sync` instead).

### The composer pin — `tools/devon_os` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it a thin surface over the os organ, routing arguments and shaping replies over the L6 kernel + the L5 snapshot service. Without that composition the `devon_os` brain tool and the `/devonos` chat surface have no job. |
| Own imports (`max_imported` 5) | `os.snapshots` (L5, `:52`) — everything else is L1 (`core.live_kernel` `:27`, `core.policy` `:28`). |
| Static importers (`min_importer` 5) | Exactly one: `agents/partner/runtime_hardware_mesh.py:523` (L5, the `/devonos` chat surface — lazy import of `devon_os_sync`, driving all six actions). So 5 <= 5 <= 5. |
| Pin rule | 5 <= 5 <= 5 ✓ |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123), `tools/ta` (slice 124), `tools/visuals_standalone` (slice 125), `community/economy_jobs` (slice 126) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/craftlauncher`: "the L5 composed tool over the L5 os.launcher organ ... it owns no pipeline of its own, only argument routing and reply shaping" — the same sentence describes `tools/devon_os` over the os organ. |

### The target module — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `os/snapshots` | 4 (`storage.*` L2 `:45`/`:376`/`:424`–`:427`/`:871`, `core.*` L1, `archives` L4 `:667`/`:695`) | 4 (`tools/devon_os` `:52`; plus `agents/partner/runtime` L5 `:5914`/`:14260`, `os/update` L5 `:113`, `cmdline/commands/recover` L7 `:14`, `cmdline/commands/snapshot` L7 `:10`) | **Mechanically pinnable at L4 (4 <= 4 <= 4) but rejected on role** (see below): it is the Fix-17 application service (transactional snapshot/restore over storage/backup, docstore, parity and archives), not a foundation leaf. Re-layering it as L4 foundation would let any L4 module import live-state snapshot/restore and misstates what it is (slice 120's lesson: mechanically clean yet role-rejected). It also buys nothing over the importer pin — scenario B removes the same single line. |
| `os` (package) | 6 (control-plane package) | — | Stays L6; the `:52` line attributes to the snapshots submodule, not the package. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/devon_os`) | 17 → **16**: the 1 devon_os line removed, **0 added** ✓ |
| B. Chain: the os.snapshots target → L4 | 17 → **16**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (see the target table above): it re-layers the Fix-17 application service as foundation, and it fixes only the same single line the importer pin already fixes, so the chain buys nothing for the subgroup. (Slice 120's lesson, at single-leg scale.) |
| C. Chain: both importer and target | 17 → **16**: 1 removed, **0 added** — redundant: the two pins remove the same line twice over. |
| D. Chain: the os.snapshots target → L2 | 17 → **18**: 1 removed, **2 ADDED** — snapshots strands its own L4 imports: `archives` (`:667`, `:695`). This bounds the chain: L4 is the lowest mechanically viable layer for snapshots, and L5 is the role-correct one. |

- **Move the consumed piece down.** `SnapshotManager` IS the os
  organ's snapshot service (point-in-time snapshots of Devon's live
  state: `VACUUM INTO` db copy, blob store, manifest, transactional
  restore with lock/dirty refusal). There is no lower-layer home
  for it; moving it is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  (tree-wide grep: `SnapshotManager` is defined only in
  `os/snapshots.py:234`).
- **Inject the manager into the tool.** Rejected as incoherent
  churn: the tool builds the manager from its own home
  (`Path.home() / ".nomorals"`) — the home is intrinsic to the
  tool, not a caller concern — and the only production callers are
  the L5 hardware-mesh mixin (which drives all six actions through
  `devon_os_sync`) and the registry's dynamic load (which has
  nothing to inject from). Threading a manager through the mixin
  would move the L5 import into an L5 module (no violation there)
  for the same outcome as one pin. The slice-112 `frame=`
  precedent does not transfer: there the injection removed the
  ONLY violation from a module with exactly one L5 production
  caller; here it would remove neither the pin nor a violation
  on the registry path.
- **Split the module** (move the snapshots/snapshot actions into
  a new L5 module, leaving the rest at L4). Rejected as vacuous:
  the file is one tool family over one organ — the snapshot
  actions ARE the module's face over the organ's snapshot
  service, alongside the kernel actions; a split would be a
  rename for the same outcome as one pin.
- **Pin `tools/devon_os` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:52` leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 16 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.devon_os` → 5, in the T1.6 agent-composition block after `community/economy_jobs`); new `test_tools_devon_os_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 142 → 143 (both mentions). |
| `docs/CAPS_SWEEP_SLICE127.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 142 → 143 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_tools_devon_os_composition_pin`
asserts the composition contract: the pin value
(`tools/devon_os` 5, the `tools` package still L4,
`os.snapshots` still L5, the `os` package still L6, and the only
static importer still L5 — `agents/partner/runtime_hardware_mesh`),
the module still statically imports `os.snapshots` (and
`core.live_kernel` — the pin re-layers the composer, it does not
remove the composition), and the `:52` leg still runs through the
same drive as
`tests/test_hardware_mesh_standalone.py`'s
`test_devon_os_tool_no_live_kernel_is_honest` against an isolated
HOME (status honest no-kernel report with the `run_chat_bot` fix;
snapshots `ok True, live_kernel False, count 0`; snapshot creates
one labelled `probe`; snapshots then lists `count 1`), and the
tools registry still loads the module dynamically by dotted name
(`registry.py:3548` `"devon_os"`, via `registry.py:3452`).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `71582e10`
  (`~/workspace/cap-sweep-scratch/s127/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (21 tests → 22 tests)

| test | before (base `71582e10`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 17 violations | FAIL — **16 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_devon_os_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 19 tests | PASS | PASS |

Before: 19 passed / 2 failed. After: 20 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted devon_os line —
`tools/devon_os.py:52`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 16 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 234 tests → 235)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 234 | 235 (+1 new test) |
| passed / failed / skipped | 230 / 3 / 1 | **231 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched module (1 file)

`test_hardware_mesh_standalone.py` (imports
`nomorals.tools.devon_os` — the only test file that does).

| | before | after |
|---|---|---|
| collected | 24 | 24 |
| passed / failed / skipped | **24 / 0 / 0** | **24 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 24/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.devon_os` 5, `nomorals.tools` 4,
`nomorals.os.snapshots` 5, `nomorals.os` 6,
`nomorals.agents.partner.runtime_hardware_mesh` 5.
`MODULE_PINS`: 143.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `devon_os_sync(action="status")` with no live kernel →
  `ok False`, "no live kernel in this process", fix mentions
  `run_chat_bot` — the kernel leg still runs.
- `devon_os_sync(action="snapshots")` → `ok True`,
  `live_kernel False`, `count 0` — the `:52` leg still runs.
- `devon_os_sync(action="snapshot", params={"label": "probe"})`
  → `ok True`, label `probe`; snapshots then lists `count 1`.
- `devon_os_sync(action="nope")` → `ok False`, `ValueError`
  unknown action.
- Full probe script: `~/workspace/cap-sweep-scratch/s127/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5 and `MODULE_PINS` 142 → 143).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–126 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s127/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s127/tmp`.

- Exit code: **0**, single attempt, ~228 s (~3.8 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 87.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–126.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s127/doctor.log`.

## Leftovers

### Remaining violations: 16 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/devon_os` subgroup is 1/1
closed. The remaining 11 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 126's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 11 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 11 singletons, one decision each —
the same per-line shape as this slice.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 16 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the devon_os pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_devon_os_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 142 → 143 (both mentions).
- `docs/CAPS_SWEEP_SLICE127.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s127/` —
  `upward_violations_before.txt` (17, base),
  `upward_violations_after.txt` (16),
  `neighbours_before.txt` / `neighbours_before.xml` (234: 230/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (235: 231/3/1),
  `owntests_before.txt` / `owntests_before.xml` (24, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (24, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin devon_os 17 -> 16, 0 added; B snapshots alone
  17 -> 16, 0 added, role-rejected; C both pins 17 -> 16, redundant;
  D snapshots -> L2 17 -> 18, +2),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (21 tests: 19/2),
  `layering_after.txt` / `layering_after.xml` (22 tests: 20/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `71582e10` used for the fail-on-base
  check of the new test).
