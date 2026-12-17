# Caps sweep — slice 129: the tools/hub_server subgroup (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–128
worked them down to **15**, all class (b). This slice resolves the
`tools/hub_server.py` subgroup — its single line, against the target
organ `hub` — by pinning the composed importer module at L5, the T1.6
shape (slice 116 stream pin, slice 117 finance pin, slice 118
core_surfaces pin, slice 119 craft pin, slice 120 sync pin, slice
121 federated_search pin, slice 122 power pin, slice 123 legal/tools
+ identity_standalone pins, slice 124 ta pin, slice 125
visuals_standalone pin, slice 126 economy_jobs pin, slice 127
devon_os pin, slice 128 mesh pin). The violation count drops 15 →
**14**. No production file was changed: the fix is one pin
adjudication in `tests/test_layering.py` (plus one-number consequences
in `ARCHITECTURE.md`). No other debt group was touched (not the other
9 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s129`, base `48bf6b29` (slice
128 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s129/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s129/upward_violations_before.txt`):
   **15 unique lines**. The 1 hub_server line is at
   `tools/hub_server.py:26` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the leg is genuine composition, not a mechanical reach, so the
   pin covers it. The target-down alternatives were simulated the
   same way and FAIL MECHANICALLY (+10 / +16) — this slice's chain
   is bounded by mechanics, not role (unlike slices 120/127/128,
   where the chain was mechanically clean and rejected on role).
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–128
   shape): 15 → 14, exactly the 1 hub_server line removed, 0 added.
   The target-down alternatives were simulated the same way (see
   below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/hub_server.py:26` | `nomorals.hub.server` | `HubServer`, `hub_config`, `serve as _serve` |

## Decision, with evidence

### The line (`:26`, the hub organ) — PIN, genuine composition

`tools/hub_server` exists only as the brain tool surface over the
hub organ: its own docstring says so ("A thin surface over
:mod:`nomorals.hub.server` — the organ owns the HTTP listener, bearer
auth, long-poll and the mesh/sync routes; the tool only routes
arguments and shapes the reply"). All four actions compose the
organ's entry points: status reads `HubServer.status_dict()` (or
`hub_config()` when nothing runs), config returns `hub_config()`,
serve starts the organ via `serve(_db(), host, port, token, ...)`,
and stop stops the `HubServer` this process started. The three
names are defined only in the hub organ (`hub_config` in
`hub/server.py:98`, `HubServer` in `hub/server.py:298`, `serve` in
`hub/server.py:1087` — tree-wide grep: no other module defines
them), and there is no lower-layer home for them. The probe drives
the leg: against an isolated NM_HOME, status / config / serve (on
a scratch port, url `http://127.0.0.1:18961`) / status-running /
stop all return `ok True` through the `:26` import — an import
failure would surface as `ok False` from `hub_server_sync`
instead.

### The composer pin — `tools/hub_server` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it a thin surface over the hub organ, routing arguments and shaping replies over the HTTP listener + bearer auth + long-poll + mesh/sync routes. Without that composition the `hub_server` brain tool, the `/hubserver` chat surface and the `nm hubserver` CLI have no job. |
| Own imports (`max_imported` 5) | `hub.server` (L5, `:26`) — everything else is L1 (`core.policy` `:25`) or L2 (`storage.db` `:27`). |
| Static importers (`min_importer` 5) | Two: `agents/partner/runtime_hardware_mesh.py:305` (L5, the `/hubserver` chat surface — a lazy import inside `_control_hubserver`) and `cmdline/commands/hubserver.py:23` (L7, the `nm hubserver` CLI — a lazy import inside `_cmd_hubserver`). So 5 <= 5 <= 5. |
| Pin rule | 5 <= 5 <= 5 ✓ |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123), `tools/ta` (slice 124), `tools/visuals_standalone` (slice 125), `community/economy_jobs` (slice 126), `tools/devon_os` (slice 127), `tools/mesh` (slice 128) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/mesh`: "a thin surface over the mesh organ ... the tool only routes arguments and shapes the reply" — the same sentence describes `tools/hub_server` over the hub organ. |

### The target module — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `hub.server` | 5 (`mesh.errors` `:50`, `mesh.transport` `:51`, `sync.engine` `:53`, `sync.errors` `:54`, `sync.store` `:55`; core L1 + storage L2 otherwise) | 4 (`tools/hub_server` `:26` — its ONLY static importer) | **Stays L5: pinning it down FAILS MECHANICALLY** (see simulations below): at L4 it strands its own five mesh/sync legs; at L2 it strands those five plus nothing else it owns. It is also role-wrong — a declared L5 organ (LAYERS: "hub": 5), peer of stream/power/mesh/sync, and the device hub's HTTP listener + bearer auth + mesh/sync routes are not foundation. |
| `hub.control` | 5 (`agents.delegation_manager` `:412`, `mesh.node` `:423`, `agents.subagents` `:437`, `tools.a2a_client` `:619`/`:769`; `tools.mcp_client` / `skills.*` L4 otherwise) | 5 (`api/control_routes` L7, `cmdline/commands/control` L7, `tools/control` L5) | Stays L5 with its organ; re-layering the hub package drags it down too (scenarios B/D add its legs as well). The `:26` leg does not touch it. |
| `hub` (package) | 5 (its `__init__.py:55` re-exports `server` — the test's own relative-import resolution, the same artifact slices 116/128 noted for the `stream`/`mesh` packages) | none | Stays L5; the `:26` line attributes to the `server` submodule, not the package. |

Note on the `hub/__init__.py` report in `diagnose.txt`: the
`nomorals.hub.__init__.server` target is the test's own
relative-import resolution of the package's re-export. The test's
own `scan_layering` handles `__init__` correctly and the package
stays L5, untouched.

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Note: the scenario labels in the script output still
carry the slice-128 names (`tools/mesh`, `mesh organ`) — a sed
artifact when the script was adapted; the pins actually applied
were `nomorals.tools.hub_server` and `LAYERS["hub"]`, and the
removed/added lines printed under each scenario prove which
modules moved.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/hub_server`) | 15 → **14**: the 1 hub_server line removed, **0 added** ✓ |
| B. Chain: the hub organ → L4 (`LAYERS["hub"] = 4`) | 15 → **24**: 1 removed, **10 ADDED** — mechanically rejected, not merely role-rejected: `hub/server.py` strands its five mesh/sync legs (`:50`, `:51`, `:53`, `:54`, `:55`) and `hub/control.py` strands five more (`:412`, `:423`, `:437`, `:619`, `:769`). |
| C. Chain: both importer and organ | 15 → **24**: 1 removed, **10 added** — the importer pin does not save the organ's legs; same +10 as B. |
| D. Chain: the hub organ → L2 | 15 → **30**: 1 removed, **16 ADDED** — the five `hub/server.py` legs plus eleven `hub/control.py` legs (its L4 `tools.mcp_client` / `skills.*` imports strand as well: `:386`, `:400`, `:579`, `:911`, `:1048`, `:1073`). This bounds the chain: L5 is the only mechanically viable layer for the hub organ, and it is also the role-correct one. |

- **Move the consumed piece down.** `HubServer` / `hub_config` /
  `serve` ARE the hub organ's listener, limits and entry point
  (a stdlib HTTP server with bearer auth, long-poll and mesh/sync
  routes over the mesh and sync organs). There is no lower-layer
  home for them; moving them is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  (tree-wide grep: each name is defined only in
  `hub/server.py`).
- **Inject the server into the tool.** Rejected as incoherent
  churn: the tool builds its server from its own home
  (`NM_HOME` / `~/.nomorals`) plus per-call host/port/token —
  the home is intrinsic to the tool, not a caller concern — and
  the only production callers are the L5 hardware-mesh mixin
  (which drives all four actions through `hub_server_sync`)
  and the L7 CLI plus the registry's dynamic load (which have
  nothing to inject from). Threading a server through the mixin
  would move the L5 import into an L5 module (no violation
  there) for the same outcome as one pin. The slice-112 `frame=`
  precedent does not transfer: there the injection removed the
  ONLY violation from a module with exactly one L5 production
  caller; here it would remove neither the pin nor a violation
  on the registry path.
- **Split the module** (move serve/stop into a new L5 module,
  leaving status/config at L4). Rejected as vacuous: the file is
  one tool family over one organ — all four actions ARE the
  module's face over the organ's listener service, sharing the
  one per-process `_HUB`; a split would be a rename for the same
  outcome as one pin.
- **Pin `tools/hub_server` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:26` leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 14 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.hub_server` → 5, in the T1.6 agent-composition block after `tools/mesh`); new `test_tools_hub_server_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 144 → 145 (both mentions). |
| `docs/CAPS_SWEEP_SLICE129.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 144 → 145 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_tools_hub_server_composition_pin`
asserts the composition contract: the pin value
(`tools/hub_server` 5, the `tools` package still L4,
`hub.server` still L5, the `hub` package still L5, and the static
importers still L5/L7 — `agents/partner/runtime_hardware_mesh`
5, `cmdline/commands/hubserver` 7), the module still statically
imports `hub.server` (the pin re-layers the composer, it does
not remove the composition), and the `:26` leg still runs
through the same drive as
`tests/test_hardware_mesh_standalone.py`'s
`test_hub_server_tool_status_and_config` against an isolated
NM_HOME (status `ok True, running False`; config `ok True`,
`max_body_bytes` 8 MiB; serve on a scratch port `ok True,
started True`; status then `running True`; stop `ok True,
stopped True`; unknown action `ok False`), and the tools
registry still loads the module dynamically by dotted name
(`registry.py:3545` `"hub_server"`) while the `nm hubserver` CLI
imports the tool, never the hub organ directly.

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `48bf6b29`
  (`~/workspace/cap-sweep-scratch/s129/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (23 tests → 24 tests)

| test | before (base `48bf6b29`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 15 violations | FAIL — **14 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_hub_server_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 21 tests | PASS | PASS |

Before: 21 passed / 2 failed. After: 22 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted hub_server line —
`tools/hub_server.py:26`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 14 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 236 tests → 237)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 236 | 237 (+1 new test) |
| passed / failed / skipped | 232 / 3 / 1 | **233 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched module (1 file)

`test_hardware_mesh_standalone.py` (imports
`nomorals.tools.hub_server` — the only test file that does).

| | before | after |
|---|---|---|
| collected | 24 | 24 |
| passed / failed / skipped | **24 / 0 / 0** | **24 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 24/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.hub_server` 5, `nomorals.tools` 4,
`nomorals.hub.server` 5, `nomorals.hub` 5,
`nomorals.agents.partner.runtime_hardware_mesh` 5,
`nomorals.cmdline.commands.hubserver` 7.
`MODULE_PINS`: 145.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `hub_server_sync(action="status")` → `ok True`, `running False`
  — nothing started in this process.
- `hub_server_sync(action="config")` → `ok True`,
  `max_body_bytes` 8 MiB.
- `hub_server_sync(action="serve", params={host 127.0.0.1, port
  18961, token "probe-token"})` → `ok True`, `started True`,
  url `http://127.0.0.1:18961`; status then `running True`.
- `hub_server_sync(action="stop")` → `ok True`, `stopped True`.
- `hub_server_sync(action="frobnicate")` → `ok False`,
  `ValueError` unknown action.
- Full probe script: `~/workspace/cap-sweep-scratch/s129/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5 and `MODULE_PINS` 144 → 145).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–128 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s129/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s129/tmp`.

- Exit code: **0**, single attempt, ~234 s (~3.9 min), captured
  directly from the foreground run. No retry was needed (unlike
  slice 128's killed attempt 1).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 86.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–128.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s129/doctor.log`.

## Leftovers

### Remaining violations: 14 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/hub_server` subgroup is 1/1
closed. The remaining 9 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 128's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 9 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/health_standalone.py`, `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 9 singletons, one decision each —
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
  green; it goes green only when the remaining 14 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the hub_server pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_hub_server_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 144 → 145 (both mentions).
- `docs/CAPS_SWEEP_SLICE129.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s129/` —
  `upward_violations_before.txt` (15, base),
  `upward_violations_after.txt` (14),
  `neighbours_before.txt` / `neighbours_before.xml` (236: 232/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (237: 233/3/1),
  `owntests_before.txt` / `owntests_before.xml` (24, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (24, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/hub_server 15 -> 14, 0 added; B hub
  organ -> L4 15 -> 24, +10, mechanically rejected; C both pins
  15 -> 24, +10; D hub organ -> L2 15 -> 30, +16),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (23 tests: 21/2),
  `layering_after.txt` / `layering_after.xml` (24 tests: 22/2),
  `doctor.log` (exit 0, single attempt, ~234 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `48bf6b29`
  used for the fail-on-base check of the new test).
