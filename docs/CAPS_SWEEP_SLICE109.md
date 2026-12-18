# Caps sweep — slice 109: triage the 81 upward-import violations, fix the mechanical `integrations` group

## What this slice did

Slice 103 unmasked 81 pre-existing upward-import violations in
`tests/test_layering.py::test_no_upward_imports`. This slice re-measured
them at base `727e7117`, classified all 81 by layer-pair and fix kind,
and fixed the one purely mechanical group: 3 violations where an L4
module imports the L5 `nomorals.integrations` package only to reach a
submodule that is itself pinned at L2. The violation count drops
81 → 78. No test rules, layer map, pin, or frozen list was changed;
no shim was created; no helper was duplicated; no redesign was
attempted.

Worktree `~/workspace/nomorals-2.0-gc-s109`, base `727e7117`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s109/tmp`.

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the failure output
   (`~/workspace/cap-sweep-scratch/s109/upward_violations_before.txt`):
   **81 lines, byte-identical set to the slice-103 list** — the count
   was not trusted blindly; it was confirmed.
2. For every violation, extracted the exact import statement and the
   imported names, then ran a tree-wide scan for each name: every
   top-level `def`/`class`/assignment defining the same name, with
   that defining module's layer (via the test's own `layer_of_dotted`
   / `MODULE_PINS`), plus a check whether the imported name is a
   submodule of the target package and that submodule's layer.
3. A violation is class (a) only when the imported name's canonical
   home is a module at or below the importer's layer — the same
   object, not a same-named different thing. Every same-name hit was
   checked for identity, not just spelling (see "Rejected
   same-name candidates" below).

## Classification summary

Counts per (source layer → target layer) pair and fix kind:

| Pair | (a) mechanical | (b) architecture debt | (c) rule question | Total |
|------|----------------|----------------------|-------------------|-------|
| L1 → L4 | 0 | 0 | 1 | 1 |
| L1 → L5 | 0 | 0 | 1 | 1 |
| L2 → L3 | 0 | 7 | 0 | 7 |
| L3 → L4 | 0 | 4 | 0 | 4 |
| L3 → L5 | 0 | 8 | 1 | 9 |
| L4 → L5 | 3 | 50 | 0 | 53 |
| L4 → L6 | 0 | 2 | 0 | 2 |
| L4 → L7 | 0 | 1 | 0 | 1 |
| L5 → L6 | 0 | 1 | 0 | 1 |
| L5 → L7 | 0 | 2 | 0 | 2 |
| **Total** | **3** | **75** | **3** | **81** |

- **(a) Mechanical re-point — 3.** One group only: L4 → L5 via
  `nomorals.integrations`, where the imported name is a submodule
  pinned at L2 (see "What changed").
- **(b) Genuine architecture debt — 75.** The imported name lives
  only in the higher-layer module; the import is load-bearing. Each
  needs a redesign, an interface inversion, or a module move — all
  out of scope for this slice. Groups and the redesign each needs are
  in Leftovers.
- **(c) Test-rule question — 3.** The layer assignment itself is
  suspect: the `MODULE_PINS` entry's own justification is
  contradicted by the violation (see "Class (c) questions"). No test
  file was changed in this slice; these are recorded as questions.

## Full 81-violation table

Class: (a) mechanical re-point, (b) architecture debt, (c) rule
question. Lines are as reported at base `727e7117`.

| # | Source (file:line) | L | Target | L | Class |
|---|--------------------|---|--------|---|-------|
| 1 | `agency/sourcehealth.py:385` | 3 | `nomorals.autonomy.knobs` | 5 | c |
| 2 | `agents/partner/runtime_meta.py:4457` | 5 | `nomorals.cmdline.dispatch` | 7 | b |
| 3 | `agents/partner/runtime_system.py:6369` | 5 | `nomorals.builders` | 7 | b |
| 4 | `cognition/surfaces.py:177` | 3 | `nomorals.agents.upgrade_queue` | 5 | b |
| 5 | `cognition/surfaces.py:427` | 3 | `nomorals.autonomy.weakness` | 5 | b |
| 6 | `cognition/surfaces.py:476` | 3 | `nomorals.missions.golden` | 5 | b |
| 7 | `cognition/surfaces.py:483` | 3 | `nomorals.missions.golden` | 5 | b |
| 8 | `cognition/surfaces.py:490` | 3 | `nomorals.agents.improvement` | 5 | b |
| 9 | `cognition/surfaces.py:523` | 3 | `nomorals.social.chat.output_style` | 4 | b |
| 10 | `commitments/service.py:212` | 2 | `nomorals.planning.commitment_sync` | 3 | b |
| 11 | `commitments/service.py:213` | 2 | `nomorals.planning.graph` | 3 | b |
| 12 | `community/economy_jobs.py:123` | 4 | `nomorals.agents.group_rhythm` | 5 | b |
| 13 | `community/economy_jobs.py:39` | 4 | `nomorals.agents.routine_jobs` | 5 | b |
| 14 | `decisions/service.py:217` | 2 | `nomorals.planning.counterfactual` | 3 | b |
| 15 | `decisions/service.py:221` | 2 | `nomorals.planning.graph` | 3 | b |
| 16 | `decisions/service.py:232` | 2 | `nomorals.planning.counterfactual` | 3 | b |
| 17 | `decisions/service.py:236` | 2 | `nomorals.planning.graph` | 3 | b |
| 18 | `finance/standalone.py:171` | 4 | `nomorals.finance.alerts` | 5 | b |
| 19 | `finance/standalone.py:234` | 4 | `nomorals.integrations` | 5 | a |
| 20 | `finance/standalone.py:255` | 4 | `nomorals.integrations` | 5 | b |
| 21 | `finance/standalone.py:435` | 4 | `nomorals.finance.alerts` | 5 | b |
| 22 | `finance/standalone.py:444` | 4 | `nomorals.finance.digest` | 5 | b |
| 23 | `finance/standalone.py:480` | 4 | `nomorals.finance.commands` | 5 | b |
| 24 | `integrations/voice_integration.py:475` | 1 | `nomorals.voice.stt` | 4 | c |
| 25 | `legal/tools.py:115` | 4 | `nomorals.agents.notifier` | 5 | b |
| 26 | `legal/tools.py:93` | 4 | `nomorals.agents.notifier` | 5 | b |
| 27 | `organs.py:133` | 1 | `nomorals.autonomy.knobs` | 5 | c |
| 28 | `planning/service.py:242` | 3 | `nomorals.commerce.logistics` | 4 | b |
| 29 | `power/jobs.py:204` | 5 | `nomorals.os.resources` | 6 | b |
| 30 | `preferences/service.py:284` | 2 | `nomorals.cognition.representation` | 3 | b |
| 31 | `security/replay.py:191` | 3 | `nomorals.browser.provision` | 4 | b |
| 32 | `security/session_forge.py:129` | 3 | `nomorals.browser.provision` | 4 | b |
| 33 | `social/chat/packs.py:1649` | 4 | `nomorals.games.onboarding` | 5 | b |
| 34 | `tools/builders.py:41` | 4 | `nomorals.builders` | 7 | b |
| 35 | `tools/codews.py:32` | 4 | `nomorals.codews` | 5 | b |
| 36 | `tools/commitments_standalone.py:46` | 4 | `nomorals.tools.scheduling` | 5 | b |
| 37 | `tools/core_surfaces.py:508` | 4 | `nomorals.context` | 5 | b |
| 38 | `tools/core_surfaces.py:538` | 4 | `nomorals.context.sections` | 5 | b |
| 39 | `tools/core_surfaces.py:539` | 4 | `nomorals.context.engine` | 5 | b |
| 40 | `tools/core_surfaces.py:551` | 4 | `nomorals.context.sections` | 5 | b |
| 41 | `tools/craft.py:101` | 4 | `nomorals.craft.coverage` | 5 | b |
| 42 | `tools/craft.py:19` | 4 | `nomorals.craft.temporary` | 5 | b |
| 43 | `tools/craft.py:33` | 4 | `nomorals.craft` | 5 | b |
| 44 | `tools/craft.py:41` | 4 | `nomorals.craft.run` | 5 | b |
| 45 | `tools/devon_os.py:25` | 4 | `nomorals.os.kernel` | 6 | b |
| 46 | `tools/devon_os.py:49` | 4 | `nomorals.os.snapshots` | 5 | b |
| 47 | `tools/federated_search.py:44` | 4 | `nomorals.search.federated` | 5 | b |
| 48 | `tools/federated_search.py:64` | 4 | `nomorals.search.status` | 5 | b |
| 49 | `tools/federated_search.py:88` | 4 | `nomorals.books.library` | 5 | b |
| 50 | `tools/federated_search.py:94` | 4 | `nomorals.wisdom.corpus` | 5 | b |
| 51 | `tools/health_standalone.py:22` | 4 | `nomorals.health.service` | 5 | b |
| 52 | `tools/hub_server.py:26` | 4 | `nomorals.hub.server` | 5 | b |
| 53 | `tools/identity_standalone.py:187` | 4 | `nomorals.agents.notifier` | 5 | b |
| 54 | `tools/integrations.py:27` | 4 | `nomorals.integrations` | 5 | b |
| 55 | `tools/mesh.py:27` | 4 | `nomorals.mesh` | 5 | b |
| 56 | `tools/models_provision.py:2080` | 4 | `nomorals.agents.partner.runtime_meta` | 5 | b |
| 57 | `tools/offline.py:24` | 4 | `nomorals.agents.offline_host` | 5 | b |
| 58 | `tools/power.py:33` | 4 | `nomorals.power.config` | 5 | b |
| 59 | `tools/power.py:34` | 4 | `nomorals.power.jobs` | 5 | b |
| 60 | `tools/power.py:35` | 4 | `nomorals.power.monitor` | 5 | b |
| 61 | `tools/shows.py:313` | 4 | `nomorals.tools.autonomy` | 5 | b |
| 62 | `tools/stream.py:106` | 4 | `nomorals.stream._poll` | 5 | b |
| 63 | `tools/stream.py:130` | 4 | `nomorals.stream.dashboard_client` | 5 | b |
| 64 | `tools/stream.py:177` | 4 | `nomorals.stream.phone_client` | 5 | b |
| 65 | `tools/stream.py:185` | 4 | `nomorals.stream.dashboard_client` | 5 | b |
| 66 | `tools/stream.py:69` | 4 | `nomorals.stream.phone_client` | 5 | b |
| 67 | `tools/stream.py:98` | 4 | `nomorals.os.timeline` | 6 | b |
| 68 | `tools/sync.py:21` | 4 | `nomorals.sync` | 5 | b |
| 69 | `tools/sync.py:22` | 4 | `nomorals.sync` | 5 | b |
| 70 | `tools/sync.py:23` | 4 | `nomorals.sync` | 5 | b |
| 71 | `tools/sync.py:24` | 4 | `nomorals.sync.jobs` | 5 | b |
| 72 | `tools/ta.py:102` | 4 | `nomorals.integrations` | 5 | a |
| 73 | `tools/ta.py:128` | 4 | `nomorals.agents.financial_expert` | 5 | b |
| 74 | `tools/ta.py:52` | 4 | `nomorals.integrations` | 5 | a |
| 75 | `tools/ta.py:896` | 4 | `nomorals.tools.trading` | 5 | b |
| 76 | `tools/travel.py:52` | 4 | `nomorals.travel.control` | 5 | b |
| 77 | `tools/visuals_standalone.py:22` | 4 | `nomorals.visuals.standalone` | 5 | b |
| 78 | `tools/visuals_standalone.py:23` | 4 | `nomorals.visuals.standalone` | 5 | b |
| 79 | `training/brain_tools.py:126` | 3 | `nomorals.self_improvement` | 5 | b |
| 80 | `training/brain_tools.py:152` | 3 | `nomorals.agents.cognition` | 5 | b |
| 81 | `training/run_plan.py:235` | 3 | `nomorals.self_improvement` | 5 | b |

## What changed — the mechanical group (3 violations)

All three import the `nomorals.integrations` package (L5) only to
reach a submodule that the layering test itself pins at L2:

- `nomorals.integrations.market_data`: 2 — "keyless market-data
  plumbing (imports only core)". Verified: it imports stdlib +
  `nomorals.core.*` only (`market_data.py:93-95`).
- `nomorals.integrations.sentinel_bridge`: 2 — "vendored-sentinel
  bridge". Verified: it imports stdlib + `nomorals.core.logging_setup`
  only (`sentinel_bridge.py:38`).

The scan attributes `from ..integrations import market_data` to the
*package* `nomorals.integrations` (L5), not to the submodule actually
bound. Re-pointing the import at the submodule records the true
target (L2) with zero behaviour change — the bound object is the same
submodule either way (`from package import submodule` and
`import package.submodule as name` bind the identical module object).

| Violation (base) | Change |
|---|---|
| `tools/ta.py:52` L4 → `nomorals.integrations` L5: `from ..integrations import sentinel_bridge as bridge` | `import nomorals.integrations.sentinel_bridge as bridge` (top-level; placed above the relative imports, the order `ruff check` requires — see Ruff) |
| `tools/ta.py:102` L4 → `nomorals.integrations` L5: `from ..integrations import market_data` (inside `_load_bars`) | `import nomorals.integrations.market_data as market_data` |
| `finance/standalone.py:234` L4 → `nomorals.integrations` L5: `from ..integrations import market_data` (inside `_backends_section`) | `import nomorals.integrations.market_data as market_data` |

Each re-point carries a short comment stating the absolute form is
deliberate (submodule pinned L2; the relative form is misattributed
to the L5 package by the scan), so a later reader does not "fix" it
back. No shim module was created; no helper was duplicated.

Why this group and no other: it is the *only* class (a) group in the
tree. The name-existence scan found no other imported name whose
canonical home sits at or below the importer's layer (see "Rejected
same-name candidates"). The other `nomorals.integrations` package
imports are not mechanical: `finance/standalone.py:255` imports
`naija_shopping`, pinned L5; `tools/integrations.py:27` imports
`expose`, an L5 submodule — re-pointing either still violates.

### Evidence per fixed import

- Fail-on-base: all three lines are in
  `upward_violations_before.txt`, regenerated at pristine base
  `727e7117` before any edit.
- Identity: `ta.bridge is nomorals.integrations.sentinel_bridge`
  (probe after the fix); `market_data.__name__ ==
  'nomorals.integrations.market_data'`.
- Live paths: `_load_bars` exercised with a stubbed `get_ohlcv`
  (returns the stubbed rows through the re-pointed lazy import);
  `_backends_section(None)` exercised (price provider reports
  `nomorals.integrations.market_data`; the neighbouring `fx` leg still
  reports `naija_shopping`, untouched).
- Module probes: `import nomorals.tools.ta` and
  `import nomorals.finance.standalone` both succeed after the fix,
  from the worktree copy.

### Rejected same-name candidates (why they are NOT class (a))

The scan surfaced same-spelled names in lower-or-equal modules; each
is a different entity, so re-pointing would change behaviour:

- `Notifier` in `nomorals.browser.jobs` (L4) is a `Callable` type
  alias, not the `agents.notifier.Notifier` class.
- `_COMMANDS` in `cognition/surfaces` (L3), `console/commands` (L5),
  `tools/plugin_control` / `tools/skill_package` (L4) are four
  different command registries; `runtime_meta.py` needs the CLI
  dispatch table from `cmdline.dispatch` specifically
  (`cli_commands=set(_COMMANDS)` alongside `PUBLIC_COMMANDS` etc.).
- `KINDS`, `describe`, `scaffold`, `Section`, `Timeline`, `Library`,
  `ACTIONS`, `serve`, `render_board`, `run_build`, `run_tests`,
  `_scheduler`, `surface` are generic names with unrelated
  definitions in the lower modules (different constants, classes,
  and functions).
- `remove_job_by_name` exists in `nomorals.scheduler.ensure` (L2)
  *and* `nomorals.agents.routine_jobs` (L5) as near-duplicates — but
  the two implementations differ: `ensure` calls
  `scheduler.remove(job_id)` unguarded, `routine_jobs` wraps it in
  `contextlib.suppress(Exception)`. Re-pointing
  `community/economy_jobs.py:39` would silently change error
  behaviour, so it is class (b): unify the two copies first, then
  re-point.
- Submodule re-points that do not help: `builders.scaffold` (L7),
  `sync.jobs` / `sync.producers` / `sync.surface` (L5),
  `integrations.naija_shopping` (L5), `integrations.expose` (L5) —
  the submodule sits above the importer, so the violation would
  remain.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 81 violations | FAIL — **78 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation count drops by exactly 3. Pair-level diff: the
`(tools/ta.py, nomorals.integrations)` pair is gone entirely;
`(finance/standalone.py, nomorals.integrations)` remains with one
line (`:258`, `naija_shopping`, class (b)). No new pairs appear; the
other six "moved" lines are the same violations at shifted line
numbers (the edits added lines above them). `test_no_upward_imports`
still fails — the remaining 78 are reported explicitly, not claimed
passing.

### Neighbours + affected modules

Before (8 files, 207 tests): 203 passed / 3 failed / 1 skipped.
Failures: `test_dynamic_imports_are_frozen`,
`test_no_upward_imports`, `test_16_layering_green`.

After (same 8 files + `tests/test_finance_standalone.py`, 221 tests,
final tree state): 217 passed / 3 failed / 1 skipped — **identical
failure names** to before, zero new failures.
`test_finance_standalone.py` (14 tests) is fully clean after the fix.

`tests/test_market_data.py` (6 failures) is a pre-existing
environment failure, proven on the pristine base: a temp worktree at
`727e7117` (`~/workspace/cap-sweep-scratch/s109/base-wt`) fails the
same 6 tests (`BinanceTests::test_klines_shape`,
`FallbackTests::test_auto_falls_to_next_source`,
`StooqTests::test_daily_csv`, `FrankfurterTests::test_daily_fixings`,
`YahooTests::test_chart_bars`, `QuoteTests::test_crypto_quote_binance`)
with no slice changes present. `market_data.py` itself was not
touched. `tests/test_ta_standalone.py` and
`tests/test_gapfix_ta_adaptive.py` cannot even be collected in this
venv (`ModuleNotFoundError: No module named 'pandas'` at their top
level) — also pre-existing and environmental; the `ta` module itself
was proven live by direct import and by exercising `_load_bars`.

Note: pytest in this repo does not print the `N passed, M failed`
summary line in the captured logs (the files end at the short test
summary); totals above are from `--collect-only` counts plus the
dots line (3 `F`, 1 `s`) and the `FAILED` list, diffed by name.

### Ruff on touched files

- Before: 8 errors — `standalone.py:17 I001`,
  `ta.py:247 I001`, `ta.py:247 F401`, `ta.py:356 I001`,
  `ta.py:475 SIM105`, `ta.py:594 F401`, `ta.py:852 F401`,
  `ta.py:896 I001` (all pre-existing).
- After: **8 errors, identical set** (same codes, shifted line
  numbers only). One intermediate layout of the new top-level
  absolute import added a 9th error (`ta.py:43 I001`); it was fixed
  by placing the absolute import above the relative imports, the
  order `ruff check` requires. (Precedent
  `tools/trading.py:45` uses the same absolute form but itself
  carries `I001` at `:33` — the slice-109 layout is the ruff-clean
  one.)
- `ruff format --check` fails on both files before and after
  (pre-existing style drift); not reformatted — a whole-file rewrite
  outside this slice.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s109/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s109/tmp`.

- Exit code: **0**, single attempt, ~270 s (~4.5 min).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 92.2GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slice 103. The 8 ✗
  are all "not provisioned/installed on this machine yet — provisions
  on demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s109/doctor.log`.

## Leftovers

### Remaining violations: 78 (75 class (b) + 3 class (c))

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here).

#### Class (b) by group — the redesign each needs

- **L2 → L3 (7)** — `commitments/service.py:212,213`,
  `decisions/service.py:217,221,232,236`,
  `preferences/service.py:284`. The L2 data organs consume L3 engines
  (`planning.graph.WorldGraph`, `planning.counterfactual`,
  `planning.commitment_sync`, `cognition.representation._ledger_for`).
  Redesign: move the consumed helpers down into the L2 organs or
  `core`, or lift these service modules to L3 (a pin — a layering
  decision), or inject the engine as a dependency at the call site.
- **L3 → L4 (4)** — `cognition/surfaces.py:523`,
  `planning/service.py:242`, `security/replay.py:191`,
  `security/session_forge.py:129`. L3 engines reaching L4 services
  (`social.chat.output_style.frame_panel`, `commerce.logistics`,
  `browser.provision`). Redesign: move each helper down to a
  lower-layer primitive module, or inject the service.
- **L3 → L5 (8)** — `cognition/surfaces.py:177,427,476,483,490`,
  `training/brain_tools.py:126,152`, `training/run_plan.py:235`.
  Cognition surfaces reaching `agents`/`missions`/`autonomy` ticks;
  training reaching `self_improvement` / `agents.cognition`.
  Redesign: invert — the L5 organs should push into the L3 surfaces
  (registration/callback at boot) instead of the L3 surfaces pulling
  them, or move the consumed ticks down.
- **L4 → L5 (50)** — the bulk, almost all `tools/*` surfaces
  composing L5 organs (`context`, `craft`, `search`, `books`,
  `wisdom`, `health`, `hub`, `mesh`, `power`, `stream`, `sync`,
  `agents.*`, `finance.*` pinned modules, `tools.*` pinned modules,
  `games.onboarding`, `codews`, `os.snapshots`, `travel.control`,
  `visuals.standalone`, `integrations.naija_shopping`,
  `integrations.expose`, plus `community/economy_jobs.py` and
  `legal/tools.py` / `social/chat/packs.py` / `tools/models_provision.py`
  / `tools/identity_standalone.py` reaching `agents.*`). Redesign:
  the known foundation-vs-composition split — split `tools/` into a
  foundation half (L4) and an agent-composition half (L5), or pin the
  composed tool modules at L5 the way T1.6 pinned `tools.deals`,
  `tools.games`, `tools.services`, etc. Pinning is a test-file change
  and was out of scope for this slice (the task forbids changing the
  layer map to excuse violations); the next slice must decide, per
  module, pin vs split. The `finance/standalone.py` intra-package
  cases (`finance.alerts` / `digest` / `commands`, all pinned L5)
  belong here too: either the L4 half stops calling the L5 half
  (move the shared pieces down) or the pin split is re-drawn.
- **L4 → L6 (2)** — `tools/devon_os.py:25` (`os.kernel.live_kernel`),
  `tools/stream.py:98` (`os.timeline.Timeline`). Redesign: inject the
  kernel/timeline at the composition root, or move the consumed API
  down out of the L6 control plane.
- **L4 → L7 (1)** — `tools/builders.py:41` (`nomorals.builders`).
  Redesign: `builders/` is an L7 entry-point organ; the tool surface
  needs a library-level API — split `builders/` into entry-point vs
  library (the L5-pinned `builders.app_builder` leaf shows the shape)
  or route through it.
- **L5 → L6 (1)** — `power/jobs.py:204`
  (`os.resources.ResourceManager`). Redesign: inject the resource
  manager or move it down out of the L6 control plane.
- **L5 → L7 (2)** — `agents/partner/runtime_meta.py:4457`
  (`cmdline.dispatch._COMMANDS`),
  `agents/partner/runtime_system.py:6369` (`nomorals.builders`).
  Redesign: the L5 partner runtime reaching L7 entry points; invert
  via a command/build registry injected at boot, or move the consumed
  tables down.
- **Near-duplicate noted, not fixed** — `remove_job_by_name` exists
  in both `scheduler.ensure` (L2) and `agents.routine_jobs` (L5) with
  different error handling (`ensure` propagates a raising
  `scheduler.remove`; `routine_jobs` suppresses it). Unify the two
  copies first, then `community/economy_jobs.py:39` becomes a
  mechanical re-point.

#### Class (c) — layer-assignment questions (3, need a ruling, not code)

1. **`organs.py:133` (L1 → L5 `autonomy.knobs`)** — the pin
   `nomorals.organs: 1` is justified in the test as "leaf event bus
   (imports nothing)", but the module imports `knob_str` from
   `autonomy.knobs`. Either the pin's fact is stale or the import
   belongs elsewhere. Question: is `organs` really a leaf, or should
   the knob read move / the pin be corrected?
2. **`integrations/voice_integration.py:475` (L1 → L4 `voice.stt`)**
   — pinned L1 as a "low-level adapter", but it imports
   `WhisperAPIBackend` from the L4 STT engine, so its true layer is
   ≥ 4 and `max_imported (4) > pin (1)` breaks the pin rule the test
   states ("max_imported <= L <= min_importer_layer"). Question: pin
   wrong, or should the backend move down?
3. **`agency/sourcehealth.py:385` (L3 → L5 `autonomy.knobs`)** —
   pinned L3 with the comment justifying it by its importers only
   (`llm/translate` L3, `agents/news` L5), but the module itself
   imports L5 `knob_int`, so `max_imported (5) > pin (3)` breaks the
   pin rule. Question: same as above — pin, or the import?

#### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `tests/test_market_data.py` — 6 failures, proven pre-existing on
  the pristine base (see Before/after). `tests/test_ta_standalone.py`
  and `tests/test_gapfix_ta_adaptive.py` cannot be collected in this
  venv (no `pandas`) — also pre-existing and environmental.

## Files changed

- `nomorals/tools/ta.py` — 2 import re-points + comments (3 lines
  of import changed, 9 comment lines added).
- `nomorals/finance/standalone.py` — 1 import re-point + comment.
- `docs/CAPS_SWEEP_SLICE109.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s109/` —
  `upward_violations_before.txt` (81, base), `upward_violations_after.txt`
  (78), `layering_before.txt`, `layering_after.txt`,
  `neighbours_before.txt`, `after.txt`, `after_final.txt`,
  `marketdata_base.txt`, `classification_table.md`, `doctor.log`,
  `nm_home/` (fresh doctor home), `base-wt/` (pristine-base worktree
  used to prove the `test_market_data` failures pre-exist).
