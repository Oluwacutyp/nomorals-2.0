# Caps sweep — slice 128: the tools/mesh subgroup (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–127
worked them down to **16**, all class (b). This slice resolves the
`tools/mesh.py` subgroup — its single line, against the target organ
`mesh` — by pinning the composed importer module at L5, the T1.6
shape (slice 116 stream pin, slice 117 finance pin, slice 118
core_surfaces pin, slice 119 craft pin, slice 120 sync pin, slice
121 federated_search pin, slice 122 power pin, slice 123 legal/tools
+ identity_standalone pins, slice 124 ta pin, slice 125
visuals_standalone pin, slice 126 economy_jobs pin, slice 127
devon_os pin). The violation count drops 16 → **15**. No production
file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
10 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s128`, base `93c222f7` (slice
127 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s128/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s128/upward_violations_before.txt`):
   **16 unique lines** (17 lines in the file: one header line). The
   1 mesh line is at `tools/mesh.py:27` — the same violation slice
   109/116 listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the leg is genuine composition, not a mechanical reach, so the
   pin covers it. The target-down alternatives were simulated the
   same way and are mechanically clean yet rejected on role — the
   slice-120/127 lesson at single-leg scale.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–127
   shape): 16 → 15, exactly the 1 mesh line removed, 0 added.
   The target-down alternatives were simulated the same way (see
   below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/mesh.py:27` | `nomorals.mesh` | `HttpTransport`, `LocalTransport`, `MeshTasks`, `NodeRegistry` |

## Decision, with evidence

### The line (`:27`, the mesh package) — PIN, genuine composition

`tools/mesh` exists only as the brain tool surface over the mesh
organ: its own docstring says so ("A thin surface over
:mod:`nomorals.mesh` — the organ owns presence (ready → suspect →
gone), the leased task queue, retry policies and capability routing;
the tool only routes arguments and shapes the reply"). All ten
actions compose the organ's entry points: nodes/register/heartbeat
compose `NodeRegistry` + `LocalTransport`, dispatch/poll/complete/
fail/pending compose `MeshTasks` through the transport, prune
composes `NodeRegistry`, and stats composes the transport. The four
names are defined only in the mesh organ (`HttpTransport` in
`mesh/http_transport.py`, `LocalTransport` in `mesh/transport.py`,
`MeshTasks` in `mesh/tasks.py`, `NodeRegistry` in `mesh/node.py`,
all re-exported by `mesh/__init__.py` — tree-wide grep: no other
module defines them), and there is no lower-layer home for them.
The probe drives the leg: against an isolated NM_HOME, register /
heartbeat / nodes / dispatch / poll / complete / pending / stats /
prune all return `ok True` through the `:27` import — an import
failure would surface as `ok False` from `mesh_sync` instead.

### The composer pin — `tools/mesh` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it a thin surface over the mesh organ, routing arguments and shaping replies over the presence table + the leased task queue. Without that composition the `mesh` brain tool and the `/mesh` chat surface have no job. |
| Own imports (`max_imported` 5) | `mesh` (L5, `:27`) — everything else is L1 (`core.policy` `:26`) or L2 (`storage.db` `:28`). |
| Static importers (`min_importer` 5) | Exactly one: `agents/partner/runtime_hardware_mesh.py:183` (L5, the `/mesh` chat surface — a lazy import of `mesh_sync` inside `_control_mesh`). So 5 <= 5 <= 5. |
| Pin rule | 5 <= 5 <= 5 ✓ |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123), `tools/ta` (slice 124), `tools/visuals_standalone` (slice 125), `community/economy_jobs` (slice 126), `tools/devon_os` (slice 127) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/devon_os`: "a thin surface over the os control plane ... the tool only routes arguments and shapes the reply" — the same sentence describes `tools/mesh` over the mesh organ. |

### The target module — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `mesh` (package) | 5 (its own submodules, via relative imports in `__init__.py`) | 5 (`tools/mesh` `:27`; plus `hub/server` L5, `hub/control` L5, `cmdline/commands/mesh` L7) | **Mechanically pinnable at L4 or even L2 (16 -> 15, 0 added, scenarios B/D) but rejected on role** (see below): it is a declared L5 organ (LAYERS: "phone-to-cloud worker mesh ... L5 organ; wraps storage.queue"), peer of stream/power/hub/sync, and re-layering it as foundation would let any L4 module import the leased task queue and presence table, mis-stating what it is (slice 120's lesson: mechanically clean yet role-rejected). It also buys nothing over the importer pin — scenarios B/D remove the same single line. |
| `mesh.transport` | 5 (intra-organ `mesh.errors`/`node`/`tasks`; core L1 + storage L2 otherwise) | 5 (`hub/server` `:51`, `mesh/http_transport` `:51`) | Stays L5 with its organ; its L5 legs are intra-organ. |
| `mesh.node` | 5 (intra-organ `mesh.errors`; core L1 + storage L2 otherwise) | 5 (`hub/control` `:423`, `mesh/http_transport` `:49`, `mesh/transport` `:16`) | Stays L5 with its organ. |
| `mesh.tasks` | 5 (intra-organ `mesh.errors`; core L1 + storage L2 otherwise) | 5 (`mesh/http_transport` `:50`, `mesh/transport` `:17`) | Stays L5 with its organ. |
| `mesh.http_transport` | 5 (intra-organ `mesh.*`; core L1 otherwise) | none | Stays L5 with its organ. |
| `mesh.errors` | 0 (stdlib only) | 5 (hub/server + the four mesh modules) | Stays L5 with its organ — a leaf only by import count; it is the organ's error vocabulary, not a foundation primitive. |

Note on the `mesh/__init__.py` report in `diagnose.txt`: the
`nomorals.mesh.__init__.errors` / `.http_transport` / `.node` /
`.tasks` / `.transport` targets are the test's own relative-import
resolution of the package's re-exports (the same artifact slice
116 noted for the `stream` package). The test's own
`scan_layering` handles `__init__` correctly and the package
stays L5, untouched — the submodule reports are regular modules
and are unaffected by that artifact.

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted):

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/mesh`) | 16 → **15**: the 1 mesh line removed, **0 added** ✓ |
| B. Chain: the mesh organ → L4 (`LAYERS["mesh"] = 4`) | 16 → **15**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (see the target table above): it re-layers the declared L5 organ as foundation, and it fixes only the same single line the importer pin already fixes, so the chain buys nothing for the subgroup. (Slice 120's lesson, at single-leg scale — same as slice 127 scenario B.) |
| C. Chain: both importer and organ | 16 → **15**: 1 removed, **0 added** — redundant: the two pins remove the same line twice over. |
| D. Chain: the mesh organ → L2 | 16 → **15**: 1 removed, **0 added** — mechanically clean too (the organ imports only core/storage plus itself), but role-rejected even more strongly than B: L2 is the persistence layer, and the leased task queue / presence table is not a persistence primitive. This bounds the chain: every layer is mechanically viable for the organ, so the decision is a role decision, not a mechanical one. |

- **Move the consumed piece down.** `HttpTransport` /
  `LocalTransport` / `MeshTasks` / `NodeRegistry` ARE the mesh
  organ's transports, task queue and presence registry (leased
  tasks with retry policies and capability routing over the
  shared database / remote hub). There is no lower-layer home
  for them; moving them is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  (tree-wide grep: each name is defined only in its mesh
  submodule, re-exported by `mesh/__init__.py`).
- **Inject the transport into the tool.** Rejected as incoherent
  churn: the tool builds its transport from its own home
  (`NM_HOME` / `~/.nomorals`, or `hub_url` / `NM_HUB_URL`) — the
  home is intrinsic to the tool, not a caller concern — and the
  only production callers are the L5 hardware-mesh mixin (which
  drives all ten actions through `mesh_sync`) and the registry's
  dynamic load (which has nothing to inject from). Threading a
  transport through the mixin would move the L5 import into an
  L5 module (no violation there) for the same outcome as one
  pin. The slice-112 `frame=` precedent does not transfer: there
  the injection removed the ONLY violation from a module with
  exactly one L5 production caller; here it would remove neither
  the pin nor a violation on the registry path.
- **Split the module** (move some actions into a new L5 module,
  leaving the rest at L4). Rejected as vacuous: the file is one
  tool family over one organ — all ten actions ARE the module's
  face over the organ's presence + queue services; a split would
  be a rename for the same outcome as one pin.
- **Pin `tools/mesh` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:27` leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 15 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.mesh` → 5, in the T1.6 agent-composition block after `tools/devon_os`); new `test_tools_mesh_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 143 → 144 (both mentions). |
| `docs/CAPS_SWEEP_SLICE128.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 143 → 144 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_tools_mesh_composition_pin`
asserts the composition contract: the pin value
(`tools/mesh` 5, the `tools` package still L4,
`mesh` still L5, and the only static importer still L5 —
`agents/partner/runtime_hardware_mesh`), the module still
statically imports `mesh` (the pin re-layers the composer, it
does not remove the composition), and the `:27` leg still runs
through the same drive as
`tests/test_hardware_mesh_standalone.py`'s
`test_mesh_round_trip_local` against an isolated NM_HOME
(register / heartbeat / nodes / dispatch / poll / complete /
pending / stats / prune all `ok True`; unknown action `ok
False`), and the tools registry still loads the module
dynamically by dotted name (`registry.py:3544` `"mesh"`) while
the `nm mesh` CLI imports the mesh organ directly, never the
tool.

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `93c222f7`
  (`~/workspace/cap-sweep-scratch/s128/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (22 tests → 23 tests)

| test | before (base `93c222f7`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 16 violations | FAIL — **15 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_mesh_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 20 tests | PASS | PASS |

Before: 20 passed / 2 failed. After: 21 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted mesh line —
`tools/mesh.py:27`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 15 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 235 tests → 236)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 235 | 236 (+1 new test) |
| passed / failed / skipped | 231 / 3 / 1 | **232 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched module (1 file)

`test_hardware_mesh_standalone.py` (imports
`nomorals.tools.mesh` — the only test file that does).

| | before | after |
|---|---|---|
| collected | 24 | 24 |
| passed / failed / skipped | **24 / 0 / 0** | **24 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 24/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.mesh` 5, `nomorals.tools` 4,
`nomorals.mesh` 5,
`nomorals.agents.partner.runtime_hardware_mesh` 5.
`MODULE_PINS`: 144.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `mesh_sync(action="register", node="phone", params={"platform":
  "termux", "capabilities": ["camera"]})` → `ok True`, node_id
  assigned — the `:27` leg still runs.
- `mesh_sync(action="heartbeat", node=node_id)` → `ok True`;
  `nodes` lists it, `count 1`.
- `dispatch` (`task_type "echo"`) → `ok True`, job_id; `poll`
  claims it; `complete` → `ok True`; `pending` no longer lists
  it; `stats` → `ok True`; `prune` → `ok True, pruned 0`.
- `mesh_sync(action="frobnicate")` → `ok False`, `ValueError`
  unknown action.
- Full probe script: `~/workspace/cap-sweep-scratch/s128/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5, `MODULE_PINS` 143 → 144, and the random ULID node/job ids).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–127 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s128/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s128/tmp`.

- Attempt 1: **killed by infra (SIGTERM) at ~228 s** — a runtime
  restart mid-run (the slice-124 pattern: empty log there; here
  the log holds 8 lines ending in `interrupted`). Worktree
  verified intact afterwards (only the two expected files
  modified) and the run re-done whole. Log:
  `~/workspace/cap-sweep-scratch/s128/doctor.log`.
- Attempt 2: **exit code 0**, ~59 s, captured directly from the
  foreground run. Log:
  `~/workspace/cap-sweep-scratch/s128/doctor2.log`.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 86.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–127.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.

## Leftovers

### Remaining violations: 15 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/mesh` subgroup is 1/1
closed. The remaining 10 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 127's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 10 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 10 singletons, one decision each —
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
  green; it goes green only when the remaining 15 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the mesh pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_mesh_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 143 → 144 (both mentions).
- `docs/CAPS_SWEEP_SLICE128.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s128/` —
  `upward_violations_before.txt` (16, base),
  `upward_violations_after.txt` (15),
  `neighbours_before.txt` / `neighbours_before.xml` (235: 231/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (236: 232/3/1),
  `owntests_before.txt` / `owntests_before.xml` (24, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (24, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/mesh 16 -> 15, 0 added; B mesh organ
  -> L4 16 -> 15, 0 added, role-rejected; C both pins 16 -> 15,
  redundant; D mesh organ -> L2 16 -> 15, 0 added, role-rejected),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (22 tests: 20/2),
  `layering_after.txt` / `layering_after.xml` (23 tests: 21/2),
  `doctor.log` (attempt 1, killed by infra at ~228 s),
  `doctor2.log` (attempt 2, exit 0), `nm_home/` (fresh doctor home),
  `base-wt/` (pristine-base worktree at `93c222f7` used for the
  fail-on-base check of the new test).
