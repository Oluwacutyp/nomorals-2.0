# Caps sweep — slice 114: resolve the L6/L7-target group (4 of 6 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–113
adjudicated the class-(c) items, the L2 → L3 group (7), the L3 → L4
group (4) and the L3 → L5 training group (3 of 8), leaving **61**,
all class (b). This slice takes the deep-layer groups — every
violation whose TARGET is L6 or L7: L4 → L6 (2), L5 → L6 (1),
L4 → L7 (1), L5 → L7 (2) — **6 violations** — and resolves **4 of
them**. The violation count drops 61 → **57**. Two fixes are pin
adjudications on the slice-110/111/112 evidence standard, one is a
production-code dependency inversion, one is a small helper move
down into `core`. The other 2 (both reaching `nomorals.builders`)
need the slice-109 "split `builders/` into entry-point vs library"
redesign — diagnosed with full evidence below as leftovers, not
forced with a pin. No other debt group was touched (not the 5
`cognition/surfaces.py` L3 → L5 items — boot-wiring redesign,
separate decision — nor the L4 → L5 bulk of 50);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s114`, base `73e1300e`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s114/tmp`.

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s114/upward_violations_before.txt`):
   **61 unique lines** (62 lines in the file: one header line). The
   L6/L7-target group is exactly the 6 slice 109 listed — confirmed,
   not trusted blindly (line numbers match slice 109: the group is
   untouched since slice 109). Extracted with a grep for the `(L6)` /
   `(L7)` target suffix, deduped with `sort -u` (the slice-111
   raw-grep trap: the `runtime_meta.py:4457` line also appears in the
   assertion-diff header of a raw pytest log — the dump script reads
   `scan_layering` directly, so no such echo exists in the list).
2. For each of the 6, read the importing module, the import line, what
   the imported name is used for, and the target module's layer and
   full import list; then ran tree-wide static-importer scans for
   every candidate pin (a script using the test's own
   `imported_nomorals` / `module_layer` / `layer_of_dotted`, saved as
   `~/workspace/cap-sweep-scratch/s114/pin_check.py`). A pin was
   accepted only if it satisfies the test's own rule —
   `max_imported <= L <= min_importer_layer` — for ALL of the
   module's imports and importers, and the full scan with the pins
   applied was run before editing to prove zero new violations
   (`simulate.py`: 61 → 59, exactly the 2 pin-resolved lines
   removed, 0 added). The two production-code fixes were verified by
   the after-run plus behaviour probes (the slice-112 shape:
   `simulate.py` covered the pins; the injection and the holder move
   were verified after editing).
3. Alternatives (move helper down / inject / re-point / pin the
   importer / pin the target) were tested per item and rejected with
   evidence (see the per-item tables).

## The L6/L7-target group — per-item diagnosis and fix

L6 is the `os/` control plane (+ `tui`); L7 is the entry-point layer
(`api`, `builders`, `cmdline`, top-level entry modules). The six:

| # | Source (file:line) | L | Target | L | Imported name |
|---|--------------------|---|--------|---|---------------|
| 1 | `power/jobs.py:204` | 5 | `nomorals.os.resources` | 6 | `ResourceManager` |
| 2 | `tools/devon_os.py:25` | 4 | `nomorals.os.kernel` | 6 | `live_kernel` |
| 3 | `tools/stream.py:98` | 4 | `nomorals.os.timeline` | 6 | `Timeline` |
| 4 | `tools/builders.py:41` | 4 | `nomorals.builders` | 7 | `KINDS, build_and_verify, describe, scaffold` |
| 5 | `agents/partner/runtime_meta.py:4457` | 5 | `nomorals.cmdline.dispatch` | 7 | `_COMMANDS` |
| 6 | `agents/partner/runtime_system.py:6369` | 5 | `nomorals.builders` | 7 | `KINDS, build_and_verify, describe, scaffold` |

### Item 1 — `power/jobs.py:204` → `os.resources` (FIXED, pin chain)

| Fact | Evidence |
|---|---|
| Import line | `_live_monitor()`: `from ..os.resources import ResourceManager` (`:204`, lazy, inside try/except whose fallback is the fail-open monitor). |
| Use | `PowerMonitor(sampler=ResourceManager)` — the live sampler for the power monitor; without it the monitor fails open honestly. Load-bearing: the `:204` leg is the only way the monitor gets a real sampler. |
| Target's layer | `os.resources` L6 (package) — but its own imports are core only once its failure ledger is adjudicated: `core.limits` (`:106`), `core.platform` (`:1263`, lazy) and `os.resources_failures` (`:104`). `resources_failures` itself imports only `core.failure_store` + `core.limits` (L1) and has exactly one static importer (`os.resources`). |
| Importers of `os.resources` | `power.jobs` (L5, `:204`), `cmdline.commands.power` / `.trigger` / `.voice` (L7). `min_importer` 5. |
| Ruling | **Pin the target, as a chain (option (v), the slice-112 browser chain): `nomorals.os.resources_failures` → L1, `nomorals.os.resources` → L5.** `resources_failures` is a core-only failure ledger — the same shape as `agency.failures` / `browser.failures` (both pinned L1); its docstring's "Stdlib only" claim was stale (it imports core) and is corrected with the pin. `resources` is the live sampler the power organ wraps; after the failures pin its `max_imported` is 1, and its lowest importer is `power.jobs` (L5), so L5 is the pin-rule layer (1 <= 5 <= 5) — the `browser.provision` shape (slice 112): infrastructure pinned at the layer of its lowest importer. Resolves the violation (L5 → L5, same layer). Lowering a target can never create an upward violation for its importers; the simulation confirms zero new violations. |
| Pin the importer? | Rejected: `power.jobs` cannot be pinned above L5 (its importers include L5 `agents`/`tools` surfaces); L5 is already its layer — the violation is the target's package-implied L6, not the importer's layer. |
| Inject? | Considered and not taken: `_live_monitor` is called internally by the power status path; the docstring already describes an injection shape ("L7 callers wire the ResourceManager in as the sampler"), but no L7 caller is in that path — the CLI power commands import `ResourceManager` directly (L7, legal). The pin chain states true facts with zero behaviour risk; injection would buy the same invariant at higher churn. |
| Move down? | Rejected: `ResourceManager` (2,100+ lines: cgroup/PSI/battery/thermal sampling) is the control-plane sampler; moving it out of `os/` is a package move, out of scope. The pin states its dependency level instead. |
| Stale claims corrected | `os/resources.py` docstring "Layer L6 of the `nomorals.os` control plane" → pinned-L5 note; `power/jobs.py:199` "L7 callers wire the L6 ResourceManager" → "the ResourceManager"; `power/__init__.py:3` "injected, never imported — L5 must not import L6" → pinned-L5 note (the monitor itself still takes the sampler injected); `agents/partner/runtime.py:629` "(os.resources, L6)" → "(os.resources, L5)". |

### Item 2 — `tools/devon_os.py:25` → `os.kernel` (FIXED, helper move down)

| Fact | Evidence |
|---|---|
| Import line | Top-level: `from ..os.kernel import live_kernel` (`:25`). |
| Use | `kernel = live_kernel()` at the top of `devon_os()` — every action reads the live kernel attached by the boot script, or reports honestly that there is none. Load-bearing: the tool IS the L6-kernel surface. |
| Target's layer | `os.kernel` L6. Its own imports are core (L1) + `.health` / `.services` (L6) + `console.failures` (L5, lazy). It cannot be pinned down: pinning the kernel to L4/L5 would re-label the control-plane kernel itself — layer-map gaming, rejected (see "What was NOT done"). |
| The imported name | `live_kernel()` / `register_live_kernel()` + the `_LIVE_KERNEL` global — a bare process-global registry defined in `os/kernel.py:39-56`. It references `OSKernel` only in annotations (lazy under `from __future__ import annotations`); at runtime it never touches the kernel implementation. |
| Importers of the holder names | Exactly one production module (`tools/devon_os`), one script (`scripts/run_chat_bot.py:358,609` — attaches/clears at boot/shutdown), one test file (`tests/test_hardware_mesh_standalone.py` — the holder round-trip test). No other production importer exists (tree-wide grep). |
| Ruling | **Move the helper down (option (i)): the holder moves to `nomorals/core/live_kernel.py`; `os/kernel.py` re-exports it; `tools/devon_os.py` re-points its import to `..core.live_kernel`.** The holder genuinely belongs lower: it is a process-global registry with zero dependence on the kernel implementation — the same shape as `core.events.global_bus`. The move is small and contained (2 functions + 1 global; importers: 1 prod module, 1 script, 1 test file) — not a module move and not a public API used across the tree. The old location keeps working as a re-export (the boot script and the holder test import from `nomorals.os.kernel` unchanged), so no external importer breaks. No behaviour change: the re-export is the same function object (probe asserts `core.live_kernel is os.kernel.live_kernel`). |
| Pin the importer? | Rejected with evidence: `tools/devon_os` cannot be pinned to L6 — its only static importer is `agents/partner/runtime_hardware_mesh` (L5, `:523`, importing `devon_os_sync` for `/devonos`), so L6 fails the pin rule (`6 > min_importer 5`, a new L5 → L6 violation). It cannot be pinned to L5 either — its own `max_imported` is 6 (via `os.kernel`). No pin works for the importer. |
| Inject? | Rejected: `devon_os()` takes no context — it is called by the tools registry wrapper, by `runtime_hardware_mesh._control_devonos`, and by the CLI, none of which carries the kernel in the call path (the runtime does hold it as `runtime._kernel`, but only for the beacon). Threading the kernel through the registry wrapper via `context.extras` would churn three call paths to replace a 12-line holder move. |
| Re-point? | No lower-layer home existed for `live_kernel` — the move creates it. |

### Item 3 — `tools/stream.py:98` → `os.timeline` (FIXED, pin)

| Fact | Evidence |
|---|---|
| Import line | `_timeline(context)`: `from ..os.timeline import Timeline` (`:98`, lazy), returning `Timeline(db_path)` from the context DB path, or `None` when the context has no DB. |
| Use | The stream tool's timeline read (events from the OS timeline DB). Load-bearing for the timeline action. |
| Target's layer | `os.timeline` L6 (package) — but its only `nomorals` import is `storage.sidecars` (L2, lazy in `Timeline.__init__` at `:304`, the sidecar-port seam for the `os-timeline` document store); everything else is stdlib (`json`, `sqlite3`, `threading`, …). `max_imported` 2. |
| Importers of `os.timeline` | `tools/stream` (L4, `:98`), `cmdline.commands.mission` / `.search` / `.stream` / `.timeline` / `cmdline.dispatch` (L7), `api.server` (L7). `min_importer` 4. |
| Ruling | **Pin the target: `nomorals.os.timeline` → L2 (option (v)).** The module is a persistence store (the SQLite event log over the core EventBus via the storage.sidecars seam), not a control-plane primitive; L2 is its true dependency level — the `scheduler.ensure` shape (`max_imported` 2, pinned 2). Pin rule: 2 <= 2 <= 4 ✓. Resolves the violation (L4 → L2, downward). The search timeline adapter keeps taking its `Timeline` injected (its LAYERS comment is corrected from "(L6)" to "(pinned L2, slice 114)"); the pin only states the store's level. |
| Move down / inject? | Not needed: the pin states a verifiable fact about the module's own imports. Moving the timeline store out of `os/` would be a package move for no benefit. |
| Stale claims corrected | `os/timeline.py` docstring "Persistent event timeline (Wave H2, L6)" → pinned-L2 note. |

### Item 4 — `tools/builders.py:41` → `nomorals.builders` (LEFT OVER)

### Item 6 — `agents/partner/runtime_system.py:6369` → `nomorals.builders` (LEFT OVER)

Both import the same four names (`KINDS, build_and_verify, describe,
scaffold`) from the `nomorals.builders` package (L7), so they share
one diagnosis. See Leftovers for the full evidence and the redesign.

### Item 5 — `agents/partner/runtime_meta.py:4457` → `cmdline.dispatch` (FIXED, injection)

| Fact | Evidence |
|---|---|
| Import line | `_control_core()`'s `audit` branch: `from ...cmdline.dispatch import _COMMANDS` (`:4457`, lazy). |
| Use | `cli_commands=set(_COMMANDS)` passed to `core.command_inventory.inventory()` alongside the chat command sets — the `/core audit` CLI-vs-chat classification. Load-bearing for the audit verb. `_COMMANDS` is "the single source of truth for 'what commands exist'" (dispatch.py:570) — a literal dict of name → `_CommandSpec(fn, needs_context)` plus a runtime `register_command()` extension point; `runtime_meta` needs the CLI dispatch table specifically (slice 109 already rejected the same-name registries in `cognition/surfaces`, `console/commands`, `tools/plugin_control`, `tools/skill_package` as different entities). |
| Target's layer | `cmdline.dispatch` L7, genuinely the CLI entry point. Cannot be pinned down: it imports every `cmdline.commands.*` module (L7). |
| The injection seam already exists | `core/command_inventory.inventory()` is DESIGNED for injection — its docstring states "The command sets are INJECTED by the caller (a higher layer that owns the surfaces, e.g. the test or a cmdline audit command). The old version imported cmdline (L7) + social/chat (L4) from core — an upward dependency the layering test rightly failed on." The L7 callers (`cmdline/commands/core_surfaces.py:36`, `cmdline/commands/meta.py:88`) already inject `set(_COMMANDS)` directly; only the L5 chat path imported it. |
| The constructor precedent | `PartnerRuntime.__init__` already injects L6 things for exactly this reason: `session_bridge` ("injected — this module is L5 and must not import `os`/L6") and `resource_advisor` ("an optional factory returning the resource manager (`os.resources.default_manager`, injected for the same layering reason)"). The two production construction sites are both L7-or-higher: `scripts/run_chat_bot.py:521` (boot script) and `cmdline/commands/voice.py:63` (L7; already injects `resource_advisor=default_manager`). |
| Ruling | **Invert via injection (option (ii), the slice-112 `frame=` precedent, following the constructor's own pattern): `PartnerRuntime.__init__` takes an optional keyword `cli_commands: Iterable[str] \| None = None`, stored as `self._cli_commands`; `_control_core` uses the injected set and never imports `cmdline`.** Both production construction sites pass it: the boot script imports `_COMMANDS` fail-open (an unwired runtime is honest, never broken) and `nm voice` imports it from `..dispatch` (same layer). When nothing is injected (tests, future construction sites), the audit branch records the honest problem "command inventory: CLI command set not wired into this runtime — the CLI side of the audit is unavailable (boot passes cli_commands in)", sets `ok` False, and omits the commands line (`format_core_reply` renders that line only `if "unclassified" in data`) — it never fabricates a `cli_count` of 0. |
| Pin the importer? | Rejected: `runtime_meta` is mixed into `PartnerRuntime` (L5, imported by `agents/partner/runtime.py` L5); pinning it to L7 would create new L5 → L7 violations from its importers. |
| Move the names down? | Rejected: the CLI verb names live in the `_COMMANDS` literal alongside their L7 handler functions; extracting a second name list into `core` would duplicate the source of truth (the dispatch comment forbids exactly that), and a runtime-registered command would be invisible to the static list — a behaviour change to the audit. |
| New test | `CoreAuditCliCommandsInjectionTest` in `tests/test_chat_jobs.py` (2 tests, both pass): unwired runtime → honest "not wired" note and no `commands: cli` line; wired runtime (`cli_commands={"core", "context", "doctor"}`) → `commands: cli 3` and no "not wired" note. |

### Pin-rule checks (from `pin_check.py`, the test's own scan)

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Rule |
|---|---|---|---|
| `os.timeline` → 2 | stdlib + `storage.sidecars` L2 (lazy `:304`) → 2 | `tools/stream` (L4), `cmdline.*` + `api.server` (L7) → 4 | 2 <= 2 <= 4 ✓ |
| `os.resources_failures` → 1 | `core.failure_store` + `core.limits` (L1) → 1 | `os.resources` (L6 at base, L5 once pinned) → 5 | 1 <= 1 <= 5 ✓ |
| `os.resources` → 5 | core L1 + `resources_failures` L1 (once pinned) → 1 | `power.jobs` (L5), `cmdline.commands.power/trigger/voice` (L7) → 5 | 1 <= 5 <= 5 ✓ |

### What was NOT done (tested, rejected)

- **Pin `os.kernel` below L6 (the chain that would fix item 2 by relabelling).** `os.health` is stdlib-only and `os.services` bottoms out at L4 (lazy `tools/browser`, `llm.router`, `social.chat.whatsapp`, `browser`), so a chain could in principle drag the kernel's `max_imported` to 5 (via lazy `console.failures`) — but the kernel IS the L6 control plane by role (lifecycle owner, service registry, health monitor, shutdown path). Re-labelling it L4/L5 to excuse one import is layer-map gaming, not a pin adjudication; the slice-111 cascade-pin rejection applies. The holder move is the honest fix.
- **Pin `tools/devon_os` to L6 or L5.** L6 fails the pin rule (its only static importer, `runtime_hardware_mesh` L5, would become a new L5 → L6 violation); L5 fails on its own imports (`max_imported` 6 via `os.kernel`). No pin works for the importer.
- **Pin `agents/partner/runtime_meta` to L7.** Its importers are L5 (`agents/partner/runtime.py`) — new L5 → L7 violations.
- **Move `ResourceManager` / `Timeline` / the kernel out of `os/`.** Package moves, out of scope; the pins state their dependency levels instead.
- **Pin any builders submodule down to resolve items 4/6.** The chain exists (see Leftovers) but re-layers the whole L7 library half — a split decision, not a slice fix. See Leftovers.
- **Re-pin any other module.** No other pin was changed; the remaining 57 violations and the 6 frozen dynamic imports are untouched.

## What changed

| File | Change |
|---|---|
| `nomorals/core/live_kernel.py` (new) | The live-kernel holder moved here from `os/kernel.py` (2 functions + 1 global, typed `Any` — core L1 may not import the L6 kernel class; the holder never calls a method on it). |
| `nomorals/os/kernel.py` | Holder removed; `live_kernel` / `register_live_kernel` re-exported from `..core.live_kernel`. `__all__` unchanged. Docstring comment records the move. |
| `nomorals/tools/devon_os.py` | Import re-pointed to `..core.live_kernel` + comment (do not "fix" it back to `os.kernel`). |
| `nomorals/agents/partner/runtime.py` | `__init__` takes optional `cli_commands: Iterable[str] \| None = None`, stored as `self._cli_commands` (set, or `None` when unwired). `Iterable` added to the `collections.abc` import. Resource-advisor comment corrected ("(os.resources, L6)" → "(os.resources, L5)"). |
| `nomorals/agents/partner/runtime_meta.py` | `_control_core` audit branch uses the injected set; the `...cmdline.dispatch` import is gone. Unwired case reports honestly, never fabricates a CLI count. |
| `scripts/run_chat_bot.py` | Boot passes `cli_commands=set(_COMMANDS)` (fail-open import) at the `PartnerRuntime` construction. |
| `nomorals/cmdline/commands/voice.py` | `nm voice` passes `cli_commands=set(_COMMANDS)` (lazy `from ..dispatch import _COMMANDS`, same layer). |
| `nomorals/os/resources.py` | Docstring only: "Layer L6" → pinned-L5 note. |
| `nomorals/os/resources_failures.py` | Docstring only: stale "Stdlib only" → "Stdlib + core only (pinned L1, slice 114)". |
| `nomorals/os/timeline.py` | Docstring only: "(Wave H2, L6)" → "(Wave H2, pinned L2 — slice 114)". |
| `nomorals/power/__init__.py` | Docstring only: "injected, never imported — L5 must not import L6" → pinned-L5 note. |
| `nomorals/power/jobs.py` | Docstring only: "L6 ResourceManager" → "ResourceManager". |
| `tests/test_layering.py` | 3 new pins + comments (`os.timeline` → 2, `os.resources_failures` → 1, `os.resources` → 5); `os` LAYERS comment notes the pinned modules; `search` LAYERS comment corrected ("(L6)" → "(pinned L2, slice 114)"). |
| `tests/test_chat_jobs.py` | `_make_runtime()` takes optional `cli_commands`; new `CoreAuditCliCommandsInjectionTest` (2 tests). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 120 → 123 (both mentions). |

No shim, no duplication, no helper copied. The holder move moves the
holder (the old location re-exports it because the boot script and the
holder test import from there — a public API with external importers,
stated here, not hidden). `MODULE_PINS` goes 120 → 123 entries;
`KNOWN_VIOLATIONS` stays 21 pairs; `KNOWN_DYNAMIC_IMPORTS` untouched.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before (base `73e1300e`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 61 violations | FAIL — **57 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted L6/L7 lines — `runtime_meta.py:4457`, `power/jobs.py:204`,
`tools/devon_os.py:25`, `tools/stream.py:98` — plus the pre-existing
`tools/devon_os.py:49` L4 → L5 `os.snapshots` line moving to `:52`
(the 3-line comment added above the imports shifts it; same
violation, same pair, not new — it belongs to the L4 → L5 bulk).
No new pair appears. `test_no_upward_imports` still fails — the
remaining 57 are class-(b) debt, reported explicitly, not claimed
passing. The two remaining L6/L7-target lines are the builders items
(see Leftovers).

### Neighbours (9 files, 221 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | 217 / 3 / 1 — **identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

(`test_16_layering_green` in `test_fix17_weaknesses.py` runs
`tests/test_layering.py` as a subprocess and expects it green; it
still fails while the 57 class-(b) violations remain, as before.)

### Own test files of the touched modules (12 files)

`test_os_timeline.py`, `test_os_resources.py`,
`test_os_resources_failures.py`, `test_resources_failures.py`,
`test_power.py`, `test_hardware_mesh_standalone.py`,
`test_chat_jobs.py`, `test_slice43_leftovers.py`,
`test_os_sweep.py`, `test_stream.py`, `test_timeline_attach.py`,
`test_timeline_organs.py` — before numbers measured in a pristine
base worktree at `73e1300e`
(`~/workspace/cap-sweep-scratch/s114/base-wt`).

| | before | after |
|---|---|---|
| collected | 269 | 271 (+2 new tests) |
| passed / failed / skipped | 267 / 2 / 0 | **269 / 2 / 0 — identical failure names** |
| failures | `test_timeline_organs.py::DataSciTimelineTests::test_load_and_drop_emit`, `test_load_survives_broken_bus` | same two, unchanged |

Both failures are pre-existing and environmental (pandas is not
installed in this venv — `LoadError: pandas is required for the
data-science workspace`); they fail identically before and after.
The 2 new tests (`CoreAuditCliCommandsInjectionTest`) pass, run
explicitly with `-v` (2 passed in 52 s).

Combined after-run (neighbours + own, 21 files, 492 tests):
486 passed / 5 failed / 1 skipped — the 5 failures are the 3
neighbour names above plus the 2 pandas names, identical to before.

### Probes (worktree copy verified on every probe)

- `nomorals.core.live_kernel is nomorals.os.kernel.live_kernel`
  (same function object) and `register_live_kernel` round-trips
  through both locations (`fake` kernel in, `None` after clear).
- `devon_os_sync(action="status")` with no live kernel → honest
  `{"ok": False, "live_kernel": False, "error": "no live kernel in
  this process"}`.
- Pin values via the test's own `layer_of_dotted`:
  `os.timeline` 2, `os.resources_failures` 1, `os.resources` 5,
  `os.kernel` 6, `tools.devon_os` 4, `cmdline.dispatch` 7.
  `MODULE_PINS`: 123.
- `power.jobs._live_monitor()` → `PowerMonitor` with the real
  sampler; `status().to_dict()` carries the full sampler surface
  (`battery_pct`, `thermal_state`, `degradation_level`, …) — the
  `:204` leg still runs.
- `tools.stream._timeline(context)` with a DB path → a `Timeline`
  instance; `Timeline().record(...)` + `recent(limit=10)` → 1 row —
  the `:98` leg still runs.
- Full probe script: `~/workspace/cap-sweep-scratch/s114/probes.py`.
  (One probe correction, not a code issue: the first draft called
  `Timeline.search("mission.transition")`, which raises an FTS5
  syntax error — the FTS query syntax rejects the dotted topic
  string. The probe was fixed to use `recent()`; `search()` itself
  was not touched.)

### Ruff on touched files

- Before (base blobs, repo config): **211 errors** across the 13
  touched files (all pre-existing).
- After (same 13 files + the new `core/live_kernel.py`): **210
  errors, identical set** — the single-count difference is a
  scratch-path artifact: the base-blob run reported one `I001` on
  `tests/test_chat_jobs.py` that disappears when the same file is
  linted inside the real worktree (ruff's first-party detection
  differs under `ruff_base/`); the file's import block is untouched
  by this slice. The new `core/live_kernel.py` is ruff-clean (0
  errors). `ruff format --check` fails on the touched files before
  and after (pre-existing style drift); not reformatted.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s114/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s114/tmp`.

- Exit code: **0**, single attempt, ~229 s (~4 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 90.8GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–113.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s114/doctor.log`.

## Leftovers

### Remaining violations: 57 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L6/L7-target group is 4/6 closed. The 57
class-(b) redesigns are spelled out in the slice-109 doc
(`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are for later
slices — none was touched here. Next: the L4 → L5 bulk (50).

#### The 2 leftover L6/L7 lines — the redesign each needs

Both reach the `nomorals.builders` package (L7) for the same four
names, from two surfaces that do the same job in different places:

| Fact | Evidence |
|---|---|
| Import lines | `tools/builders.py:41`, inside `register()`: `from ..builders import KINDS, build_and_verify, describe, scaffold` — the `build_project` brain tool (kinds/describe/scaffold/verify, the full lifecycle). `agents/partner/runtime_system.py:6369`, inside `_control_build()`: `from ...builders import KINDS, build_and_verify, describe, scaffold` — the `/build` chat command (same template pipeline; "Same organ as CLI `nm build` and the `build_project` brain tool"). |
| Use | Both load-bearing: the tool surface and the chat surface over the template pipeline. |
| Where the names live | `KINDS` (`scaffold.py:40`), `describe` (`scaffold.py:193`), `scaffold` (`scaffold.py:233`) and `build_and_verify` (`verify.py:210`). The scan attributes `from ..builders import X` to the *package* (`nomorals.builders`, L7), not the submodule actually bound — the slice-109 mechanical re-point shape. |
| The submodules are leaves | Every `builders/` library module is core-only by content (verified by the test's own scan): `scaffold` imports `core.errors`/`core.logging_setup`/`core.text` (L1) only (`max_imported` 1); `export` and `install` and `run` import core only (`max_imported` 1); `style` imports no `nomorals` module at all; `smoke` imports core + `.run`; `verify` imports core + the siblings (`.export`, `.install`, `.run`, `.scaffold`, `.smoke`, `.style`). The `builders.app_builder` leaf is already pinned L5 — the shape exists. |
| Importers (direct-submodule) | `scaffold`: `builders.verify` (L7), `cmdline.commands.benchmark` (L7). `verify`: `builders.deliver` (L7) only. `export`/`install`/`run`/`smoke`/`style`: only `builders/*` and `cmdline.commands.benchmark` (all L7). The package-level importers are `tools/builders` (L4, `:41`), `runtime_system` (L5, `:6369`), `runtime_media` (L5, `:13948` — that one imports the pinned `app_builder` submodule, not the package; verified by target), `builders/__init__` (L7), `builders.deliver` (L7), `cmdline.commands.benchmark`/`builders` (L7), `tools/build_app` (L7, pinned). |
| The pin chain that would resolve them | Pin `export`/`install`/`run`/`smoke`/`style` at L1 (core-only leaves, the `autonomy.knobs` shape), then `scaffold` and `verify` at L4 (their lowest importers after re-pointing are `tools/builders` L4), then re-point the two package imports at the submodules (`from ..builders.scaffold import KINDS, describe, scaffold`, `from ..builders.verify import build_and_verify`). That is 7 pins + 2 re-points, and it re-layers the whole L7 library half as L1/L4 — i.e. the slice-109 "split `builders/` into entry-point vs library" redesign done via pins. |
| Why it is a leftover, not forced here | That chain is a package-split decision, not a slice fix: it re-layers an entire L7 package's library half in one slice, it decides the library/entry-point boundary for every `builders/` module at once (including `deliver`, which stays L7 and imports the pinned modules), and the alternative — actually moving the library modules out of `builders/` — is a package move. Either route needs the boot-wiring/architecture call on where the boundary sits; this slice's task directs diagnosing it as a leftover rather than forcing the pins. |
| Inject? | Rejected for both: neither surface has an L7 caller in its path to inject from. `tools/builders.register()` is invoked by the tools registry by dotted name; `_control_build()` is invoked by the chat dispatcher (L5). Threading four callables through the registry / the chat dispatcher would move the L7 import into the registry (a new violation there) or churn the registry's calling convention for one tool and one chat command. |
| Pin the importers? | Rejected: pinning `tools/builders` to L7 would make a tools module an entry-point module (and its static importers are the L4 registry path); pinning `runtime_system` (the whole L5 partner runtime system surface) to L7 is absurd and would create new violations from its L5 importers. |
| Pin the package `nomorals.builders` down? | Rejected: the package holds the L7 lifecycle (`run`/`serve`/`smoke` entry points, `__init__` re-export surface, `deliver`); its layer is genuinely L7. Only the library half is pinnable, which is the split above. |

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 57 class-(b)
  violations are repaired.
- `test_timeline_organs.py::DataSciTimelineTests::test_load_and_drop_emit`
  and `test_load_survives_broken_bus` fail in this worktree (pandas
  not installed in the venv) — pre-existing, environmental, unrelated
  to layering; they fail identically before and after.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's
  side finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the L6/L7 group — left for a census slice. (This slice's 2 new
  tests widen the gap by 2, as slice 112's 1 new test did by 1.)

## Files changed

- `nomorals/core/live_kernel.py` — new: the live-kernel holder.
- `nomorals/os/kernel.py` — holder moved out, re-exported.
- `nomorals/tools/devon_os.py` — import re-pointed to `core.live_kernel`.
- `nomorals/agents/partner/runtime.py` — `cli_commands` constructor
  parameter + storage; resource-advisor comment corrected.
- `nomorals/agents/partner/runtime_meta.py` — `_control_core` audit
  uses the injected CLI set; `cmdline.dispatch` import removed.
- `scripts/run_chat_bot.py` — boot passes `cli_commands`.
- `nomorals/cmdline/commands/voice.py` — `nm voice` passes
  `cli_commands`.
- `nomorals/os/resources.py`, `nomorals/os/resources_failures.py`,
  `nomorals/os/timeline.py`, `nomorals/power/__init__.py`,
  `nomorals/power/jobs.py` — docstring corrections only (stale layer
  claims).
- `tests/test_layering.py` — 3 new pins + comments; `os` and
  `search` LAYERS comments.
- `tests/test_chat_jobs.py` — `_make_runtime(cli_commands=...)` + 2
  new tests.
- `ARCHITECTURE.md` — `MODULE_PINS` count 120 → 123 (both mentions).
- `docs/CAPS_SWEEP_SLICE114.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s114/` —
  `upward_violations_before.txt` (61, base),
  `upward_violations_after.txt` (57), `before_sorted.txt`,
  `after_sorted.txt`, `layering_after.txt`,
  `neighbours_before.txt`, `after_all.txt` (neighbours + own,
  after), `owntests_before.txt` (base worktree),
  `pin_check.py` (static-importer scans),
  `simulate.py` (pre-edit full-scan simulation of the 3 pins:
  61 → 59, exactly the 2 pin-resolved lines removed, 0 added),
  `dump_violations.py`, `probes.py`, `ruff_before.txt`,
  `ruff_after.txt`, `ruff_before_concise.txt`,
  `ruff_after_concise.txt`, `ruff_base/` (base blobs for the ruff
  before-count), `doctor.log`, `nm_home/` (fresh doctor home),
  `base-wt/` (pristine-base worktree at `73e1300e` used for the
  own-test before-numbers).
