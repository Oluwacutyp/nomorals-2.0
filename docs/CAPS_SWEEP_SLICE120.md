# Caps sweep — slice 120: the tools/sync.py subgroup (4 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–119
worked them down to **37**, all class (b). This slice resolves the
`tools/sync.py` subgroup — all 4 of its lines, all against the one
target organ `nomorals.sync` — by pinning the composed tool module
at L5, the T1.6 shape (slice 116 stream pin, slice 117 finance pin,
slice 118 core_surfaces pin, slice 119 craft pin). The violation
count drops 37 → **33**. No production file was changed: the fix is
one pin adjudication in `tests/test_layering.py` (plus one-number
consequences in `ARCHITECTURE.md`). No other debt group was touched
(not the other 28 L4 → L5 lines, nor the 5 `cognition/surfaces.py`
L3 → L5 boot-wiring items); `test_dynamic_imports_are_frozen` (6
dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s120`, base `a9fb9647` (slice 119
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s120/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s120/upward_violations_before.txt`):
   **37 unique lines** (38 lines in the file: one header line). The 4
   sync lines are at `:21`, `:22`, `:23`, `:24` — the same violations
   slice 109/116 listed, line numbers confirmed at base (they were
   not recorded per-line in the slice 116 table).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Simulated the pin in memory against the FULL violation list
   before editing (`simulate.py`, the slice-112–119 shape):
   37 → 33, exactly the 4 sync lines removed, 0 added.
4. Tested the pin-the-targets-down alternative the same way
   (`simulate_chain.py`): unlike craft (slice 119: +15), the sync
   chain is mechanically clean — 37 → 33, 0 added — so it is
   rejected on role, not mechanics (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 4 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/sync.py:21` | `nomorals.sync` (package) | `jobs as _jobs` (in `sync_tool`, `auto` action) |
| 2 | `tools/sync.py:22` | `nomorals.sync` (package) | `producers as _producers` (in `sync_tool`, `publish`/`apply`) |
| 3 | `tools/sync.py:23` | `nomorals.sync` (package) | `surface as _surface` (in `sync_tool`, every other action + tick) |
| 4 | `tools/sync.py:24` | `nomorals.sync.jobs` | `SYNC_TOOL` (in `register`, the tick tool name) |

Note on attribution: lines 1–3 are `from ..sync import <submodule>`
statements, so the test's scan attributes them to the `nomorals.sync`
package target (not the submodule) — the same attribution shape as
the slice-116 stream lines. The `sync` package re-exports the
submodules, so `_jobs`/`_producers`/`_surface` are the organ's
modules reached through its package surface.

## Per-line decisions, with evidence

All four lines are one decision — they are all legs of the same
`sync` tool, the brain's handle on multi-device replication
(`/sync`, `nm sync`, plus the `__sync_tick__` scheduler tick). Per
line:

### Line 1 (`:21`, `_jobs`, `auto` action) — PIN

The `auto` action is the autosync lifecycle: `on` calls
`_jobs.start_autosync`, `off` calls `_jobs.stop_autosync`, status
calls `_jobs.autosync_stats`. The probe drives it with no scheduler
and gets the honest `{'ok': True, 'running': False, 'stats':
{'runs': 0, ...}}` shape. There is no lower-layer home for the
autosync lifecycle — it is the organ's scheduler job.

### Line 2 (`:22`, `_producers`, `publish`/`apply`) — PIN

`publish` moves organ state (preference weights) into namespaces
through `_producers.publish_from_context` and `apply` moves merged
state back through `_producers.apply_to_context`. The producers
module is the organ's namespace-publishing rung (defined only in
`sync/producers.py`); the two actions exist only to drive it.

### Line 3 (`:23`, `_surface`, every other action + tick) — PIN

`build_session` plus `status_op`, `run_sync`, `preview_op`,
`history_op`, `gc_op`, `digest_op`, `peer_info_op`, `ns_op` and
`run_sync_tick` — the surface is the organ's whole operation set,
and the tool's thirteen actions are thin dispatches over it (the
module's own docstring: "this module is only the surface"). The
probe's put/get round-trip, status, keys, push-to-peer and
namespace legs all run through it. There is no lower-layer home
for any of it.

### Line 4 (`:24`, `SYNC_TOOL`, tick registration) — PIN

`SYNC_TOOL` (`"__sync_tick__"`, defined only in `sync/jobs.py:42`)
is the name the scheduler tick tool registers under; the tick runs
one device-sync tick (publish organ state, two-way sync, apply
merged state back). The probe runs the tick and gets `ok`. A job
name constant of the organ, not a mechanical reach.

### The composer pin — `tools/sync` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it "the brain's handle on multi-device replication", and the tool exists only to drive the L5 sync organ across its actions (status/keys/get/put/delete/push/pull/both/preview/history/gc/digest/peer/publish/apply/ns/auto + the `__sync_tick__` tick). Without that composition the tool has no job. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:20`), `sync` package (`:21`/`:22`/`:23`), `sync.jobs` (L5, `:24`) — everything except the sync organ is L1. |
| Static importers (`min_importer` — none) | **Zero production static importers**, per the test's own scan (diagnose.txt) and a tree-wide grep over `nomorals/` + `tests/`: the tools registry loads it dynamically by dotted name (`registry.py:3610` — `"sync"`), and the `nm sync` CLI (`cmdline/commands/sync.py`) imports the sync organ directly (`...sync`, `...sync.cli`), never the tool. So 5 <= 5 <= (no importer) satisfies the pin rule. |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

### The pin-the-targets-down alternative — TESTED, MECHANICALLY CLEAN, REJECTED ON ROLE

The chain-down was simulated against the full list, not just
asserted away (slice 118's lesson: always simulate the full list):

| Simulation | Result |
|---|---|
| Straight chain: the sync organ (package prefix + all 12 modules) → L4 (`simulate_chain.py`) | 37 → **33**: the 4 sync lines removed, **0 NEW violations added**. Mechanically clean — unlike craft (slice 119: +15). |

The chain is clean because the organ imports nothing above L4 once
pinned: `sync/jobs` imports only `sync.*` + core, `sync/surface`
imports `sync.*` + `storage.db` (L2) + `social.chat.tgbot_buttons`
(L4), `sync/producers` imports `sync.*` + `preferences.store` (L2).
So the rejection is a role judgement, made explicitly rather than
hidden behind a mechanical excuse:

- **The organ is a declared L5 organ.** `LAYERS` says: "sync/:
  multi-device state replication (LWW). L5 organ; owns its store."
  It sits beside `stream`/`power`/`hub`/`mesh` at L5 — the hub
  (L5) serves mesh + sync as its transport peers. Re-layering all
  12 modules of the organ (`__init__`, `cli`, `config`, `engine`,
  `errors`, `http_peer`, `jobs`, `namespaces`, `ns_store`,
  `producers`, `store`, `surface`) to L4 to fix 4 lines in one tool
  mis-states what the organ is: a replication organ with its own
  store, scheduler job, HTTP peer and CLI is an application-level
  organ, not a foundation service.
- **Nothing below L4 consumes it, so L4 buys nothing.** The
  organ's consumers are L5 (the partner runtime imports
  `sync.jobs` `:4427` and `sync.surface` `:15190`) and L7 (the
  `nm sync` CLI) — plus the tool itself. Pinning it down would
  change the layer of 12 modules and the `LAYERS` entry for a fix
  the 1-pin composition statement already makes, with a far
  bigger blast radius in the architecture map.
- **Precedent.** Slices 116/118/119 all chose the composition pin
  for the tool and kept the organ at L5; the same shape holds here,
  with the role argument stated instead of a mechanical one.

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `sync.jobs` | 5 (`sync.config` `:28`, `sync.producers` `:137`, `sync.engine` `:138`, `sync.surface` `:139`, core L1) | 4 (tools/sync `:24`) | No pin works alone: `max_imported` 5 > `min_importer` 4. Only pinnable as a chain after the organ pins down — the rejected re-layering. Its other importers are L5 (`agents/partner/runtime` `:4427`, `sync/cli` `:178`, `sync/surface` `:860`). |
| `sync.surface` | 5 (`sync.*` + `social.chat.tgbot_buttons` L4 `:517`/`:527`, `storage.db` L2) | 5 (runtime `:15190`, `sync/cli` `:18`, `sync/jobs` `:860`) | Stays L5; no L4 importer at all — the tool reaches it through the package surface, not a static import. |
| `sync.producers` | 5 (`sync.namespaces`/`ns_store`, `preferences.store` L2) | 5 (`sync/cli` `:18`, `sync/jobs` `:137`, `sync/surface` `:215`/`:257`/`:840`) | Stays L5; no L4 importer at all. |
| `sync` (package) | 5 (re-export surface over the submodules) | 4 (tools/sync) | The `:21`–`:23` lines attribute to the package; pinning the package down is the LAYERS change in the chain above — and via the longest-prefix rule it drags every submodule to L4, which is what the chain simulation measures (clean, but the re-layering above). |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed names ARE the
  organ (`build_session`, `status_op`/`run_sync`/`ns_op`,
  `publish_from_context`/`apply_to_context`, `start_autosync`/
  `stop_autosync`/`autosync_stats`, `SYNC_TOOL`). There is no
  lower-layer home for any of them; moving them is moving the
  organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide, the names are defined only in the L5
  sync modules: `SYNC_TOOL` in `sync/jobs.py:42`,
  `build_session` in `sync/surface.py:117`).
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
- **Split the module** (move the `sync` tool into a new L5 module,
  leaving nothing at L4 — the whole file is the one tool).
  Rejected as vacuous: the file is a single tool with a single
  `register` (the `sync` tool + the `__sync_tick__` tick); there is
  nothing to leave behind at L4, so a split would be a rename for
  the same outcome as one pin.
- **Pin `tools/sync` below L5.** Fails on its own imports
  (`max_imported` 5 via the sync organ).
- **Re-pin any other module.** No other pin was changed; the
  remaining 33 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.sync` → 5, in the T1.6 agent-composition block after `tools.craft`); new `test_tools_sync_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 134 → 135 (both mentions). |
| `docs/CAPS_SWEEP_SLICE120.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 134 → 135 entries; `KNOWN_VIOLATIONS` stays 21
pairs; `KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity
noticed, not fixed (out of scope): the `sync/__init__.py` relative
imports resolve to phantom `nomorals.sync.__init__.*` targets in
the diagnose script's importer scan (the same quirk slices 116/118/
119 recorded for `stream`/`context`/`craft`) — the test's own
`scan_layering` handles `__init__` correctly and the package stays
L5, untouched.

### The new test

`TestLayering.test_tools_sync_composition_pin` asserts the
composition contract: the pin value (`tools.sync` 5, the sync
organ still L5, the `tools` package still L4), the module still
statically imports the sync package + sync.jobs (the pin re-layers
the composer, it does not remove the composition), every leg still
runs through the real `ToolRegistry` (put/get round-trip, status,
keys, push-to-peer, namespaces, publish, auto status, the
`__sync_tick__` tick, unknown-action error — the same drive as
`tests/test_sync_standalone.py`'s `BrainToolTests`), and the
`nm sync` CLI still does NOT import the tool while still importing
the organ.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `a9fb9647`
  (`~/workspace/cap-sweep-scratch/s120/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).
- **One probe correction, not a code issue**: the probe script first
  asserted the `auto` status reply contains `"enabled"` or
  `"autosync"` — it does not: the real shape is `{'ok': True,
  'running': False, 'stats': {'runs': 0, ...}}`. Both the probe
  script and the test now assert that real shape.

## Before / after

### `tests/test_layering.py` (13 tests → 14 tests)

| test | before (base `a9fb9647`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 37 violations | FAIL — **33 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_sync_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 11 tests | PASS | PASS |

Before: 11 passed / 2 failed. After: 12 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted sync lines — `:21` (sync package), `:22` (sync package),
`:23` (sync package), `:24` (sync.jobs) — and nothing else. No new
pair appears. `test_no_upward_imports` still fails — the remaining
33 are class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 226 tests → 227)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 226 | 227 (+1 new test) |
| passed / failed / skipped | 221 / 4 / 1 | **223 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green`, `test_group_quickstart_moves_estate_money_exactly` | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` — **identical stable names** |

The 4th before-failure is a pre-existing flake, not a slice
effect: `test_slots_quickstart.py::SlotsQuickstartGroupTests::test_group_quickstart_moves_estate_money_exactly`
fails in the combined before-run but **passes alone at base**
(1 passed, run explicitly before any edit — a different slots
test than slice 116's `test_fresh_table_bets_and_spins_in_one_command`
flake, same shape), and does not reproduce in the combined
after-run. The +2 passed is the new test plus the flake not
reproducing. No new failure was introduced.

### Own test files of the touched modules (4 files, junitxml)

`test_sync.py`, `test_sync_standalone.py` (imports
`nomorals.tools.sync`), `test_sync_sweep.py`,
`test_gapfix_sync_namespaces.py` — the sync-organ suites plus the
file that imports the tool module.

| | before | after |
|---|---|---|
| collected | 99 | 99 |
| passed / failed / skipped | **99 / 0 / 0** | **99 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 99/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.sync` 5, `nomorals.sync` 5,
`nomorals.sync.jobs` 5, `nomorals.sync.surface` 5,
`nomorals.sync.producers` 5, `nomorals.tools` 4. `MODULE_PINS`: 135.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `sync(action="put", key="theme", value={"mode": "dark"})` → ok;
  `get` returns `{"mode": "dark"}` — the `:23` surface leg still
  runs.
- `sync(action="status")` → ok; `keys` lists `theme` — the `:23`
  leg still runs.
- `sync(action="push")` → ok and the peer store holds `theme` —
  the `:23` `run_sync` leg still runs.
- `ns create/put/get prefs` → `{"lang": "en"}` — the `:23` `ns_op`
  leg still runs.
- `sync(action="publish")` → ok — the `:22` producers leg still
  runs.
- `sync(action="auto")` → `{'ok': True, 'running': False,
  'stats': {'runs': 0, ...}}` — the `:21` jobs leg still runs
  (see the probe correction above).
- `__sync_tick__` tick → ok — the `:24` `SYNC_TOOL` leg still
  runs.
- `sync(action="frobnicate")` → the unknown-action error.
- The registry still loads `nomorals.tools.sync` by dotted name
  (`reg.get("sync")` / `reg.get("__sync_tick__")` are not None).
- Full probe script: `~/workspace/cap-sweep-scratch/s120/probes.py`
  (one probe correction, not a code issue — see above).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–119 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s120/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s120/tmp`.

- Exit code: **0**, single attempt, ~236 s (~3.9 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 89.1GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–119.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s120/doctor.log`.

## Leftovers

### Remaining violations: 33 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The tools/sync subgroup is 4/4 closed. The
remaining 28 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 119's grouping):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/federated_search.py` | 4 | Four organs (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) — less coherent; split by organ or take per-organ. |
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 4-line multi-organ group
(`federated_search`) or the 3-line single-organ groups (`power`,
`agents.notifier`) — the same shape as this slice and slice 116.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 33 class-(b)
  violations are repaired.
- `test_slots_quickstart.py::SlotsQuickstartGroupTests::test_group_quickstart_moves_estate_money_exactly`
  is flaky in the combined run (fails in the before-run, passes
  alone at base and does not reproduce in the combined after-run) —
  pre-existing, unrelated to layering; needs a flake investigation
  of its own. (Slice 116 recorded the same shape for a different
  slots test, `test_fresh_table_bets_and_spins_in_one_command`.)
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the sync pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_sync_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 134 → 135 (both mentions).
- `docs/CAPS_SWEEP_SLICE120.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s120/` —
  `upward_violations_before.txt` (37, base),
  `upward_violations_after.txt` (33),
  `neighbours_before.txt` / `neighbours_before.xml` (226: 221/4/1),
  `neighbours_after.txt` / `neighbours_after.xml` (227: 223/3/1),
  `owntests_before.txt` / `owntests_before.xml` (99, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (99, 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate.py` / `simulate_out.txt` (pre-edit full-scan simulation:
  37 → 33, exactly the 4 lines removed, 0 added),
  `simulate_chain.py` / `simulate_chain_out.txt` (chain-down:
  37 → 33, 0 added — mechanically clean, rejected on role),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt` (one probe correction),
  `ruff_before.txt` / `ruff_after.txt`, `newtest_base.txt`
  (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_after.txt` / `layering_after.xml` (14 tests: 12/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `a9fb9647` used for the fail-on-base
  check of the new test).
