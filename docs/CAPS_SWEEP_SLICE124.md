# Caps sweep — slice 124: the tools/ta subgroup (2 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–123
worked them down to **23**, all class (b). This slice resolves the
`tools/ta.py` subgroup — both of its lines, against two different
targets (`agents.financial_expert` and `tools.trading`, the latter
itself an L5-pinned tools module) — by pinning the composed importer
module at L5, the T1.6 shape (slice 116 stream pin, slice 117 finance
pin, slice 118 core_surfaces pin, slice 119 craft pin, slice 120 sync
pin, slice 121 federated_search pin, slice 122 power pin, slice 123
legal/tools + identity_standalone pins). The violation count drops
23 → **21**. No production file was changed: the fix is one pin
adjudication in `tests/test_layering.py` (plus one-number consequences
in `ARCHITECTURE.md`). No other debt group was touched (not the other
16 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s124`, base `6e900882` (slice 123
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s124/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s124/upward_violations_before.txt`):
   **23 unique lines** (24 lines in the file: one header line). The 2
   ta lines are at `tools/ta.py:135` and `tools/ta.py:903` — the same
   violations slice 109/116 listed, line numbers confirmed at base
   (they shifted since slice 109: `:128` → `:135` and `:896` → `:903`,
   from slice 109's own re-point edits above them; same violations).
   Note slice 109 already re-pointed two OTHER ta.py lines (`:52`
   and `:102`, `integrations` class-(a) mechanical reaches) to the
   L2-pinned submodules — those are not this slice's lines.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER LINE, as the task required for this
   two-target subgroup — and found both legs are genuine
   composition, not mechanical reaches (see below), so one pin
   covers both lines. The split-decision question was asked and
   answered with evidence per line, not assumed.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–123
   shape): 23 → 21, exactly the 2 ta lines removed, 0 added. The
   target-down alternatives were simulated the same way (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 2 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/ta.py:135` | `nomorals.agents.financial_expert` | `FinancialExpert` (in `ta_backtest`) |
| 2 | `tools/ta.py:903` | `nomorals.tools.trading` | `_daily_live_loss_pct`, `_error_count`, `_trading_settings`, `_valid_unlock` (in `ta_status`) |

Note on the shape: both are LAZY imports — each lives inside its tool
function, not at module top level (`:135` inside `ta_backtest`,
`:903` inside `ta_status`). The test's scan walks the whole AST, so
laziness does not exempt them — and it should not: the layering rule
is about the dependency, not the import site. The pin states the
dependency's level either way.

## Per-line decisions, with evidence

### Line 1 (`:135`, ta_backtest → financial_expert) — PIN, genuine composition

`ta_backtest` delegates the run to `FinancialExpert` — the tool's own
docstring: "Delegates the run to FinancialExpert — this tool adds the
evidence write and the decay-weighted history, nothing else." The
backtest IS the delegation: the tool constructs
`FinancialExpert(context)`, runs `expert.backtest(...)`, and only adds
the evidence-store write and the decay-weighted history on top.
`FinancialExpert` is defined only in `agents/financial_expert.py:426`
(tree-wide grep: no other module defines it), and has no lower-layer
home. The probe drives the leg: with the bar fetch stubbed at the
`get_ohlcv` network boundary, the call raises the expert's own
`SentinelError("market data unreachable for BTC/USDT [crypto]...")`
— proving the import, the construction and `_load_bars` all executed
(a failed import would raise `ModuleNotFoundError` instead).

### Line 2 (`:903`, ta_status → tools.trading) — PIN, genuine composition of a sibling tool surface

`ta_status` reads the live gates through the trading module's own
private helpers — by explicit design, not by accident. The module
docstring states it twice: "Live trading stays gated exactly where
it was (`tools/trading.py`'s gates: settings + 24h unlock +
daily-loss limit + error budget) — these tools never bypass, weaken,
or re-implement those gates", and the code comment at the import:
"read through the trading module's own helpers, so the status can
never drift from the gates that actually guard live orders. Live is
INERT unless every one passes." The status action's job is to report
those gates; the gates live in trading. This is composition of a
sibling L5 tool surface, not a mechanical reach for a lower helper:
the four helpers are defined only in `tools/trading.py`
(`_trading_settings` `:86`, `_error_count` `:155`,
`_daily_live_loss_pct` `:172`, `_valid_unlock` `:263`), they ARE the
trading tool's gate state, and there is no lower-layer home for them
— moving them down would split the gates away from the tool that
guards live orders. The probe drives the leg: with `probe=False` and
no db in the context, the gates report the honest `SentinelError`
"no database in this context — gates unreadable, live treated as
inert" with `live_inert True` — proving the import executed (an
import failure would surface as `ModuleNotFoundError` in the gates
error instead).

### The split question — asked per line, answered the same way

This subgroup has two different targets, so a single pin was NOT
assumed honest for both: each leg was checked for a mechanical reach
(a lower-layer name reached through an L5 module) versus genuine
composition. The verdict is the same for both, on different evidence:
the backtest leg delegates to the organ (the tool adds nothing but
evidence on top), and the status leg reads the sibling tool's gates
by the module's own stated design (never re-implement the gates).
Neither leg has a lower-layer home to re-point at or move down to.
One pin therefore honestly covers both lines — a split fix would be
two different spellings of the same wrong move (see the chain
simulations: every target-down variant adds violations).

### The composer pin — `tools/ta` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it "Devon's direct front door to `nomorals.ta`", and its seven actions compose the L3 ta organ (indicators/strategies/signals/risk/regime/pipeline/meta) with the L5 financial-expert organ (backtest) and the L5 trading tool (live gates in status). Without that composition the backtest has no run and the status has no gates to report. |
| Own imports (`max_imported` 5) | `core.logging_setup` (L1, `:55`), `core.policy` (L1, `:56`), `integrations.sentinel_bridge` (L2, `:53`), `integrations.market_data` (L2, `:109`), `accounts.vault` (L2, `:859`), `ta.*` (L3, `:95`/`:239`/`:254`–`:257`/`:296`/`:363`/`:528`/`:601`–`:604`/`:632`/`:668`/`:837`/`:887`/`:935`), `agents.financial_expert` (L5, `:135`), `tools.trading` (L5, `:903`) — everything except the two L5 legs is ≤ L3. |
| Static importers (`min_importer`) | **None** — no module in the tree imports `tools.ta` statically (tree-wide grep; the only other importers are tests). The tools registry loads it dynamically by dotted name (`registry.py:3636` `"ta"`, loaded via `registry.py:3452` `import_module(f"{__package__}.{name}")`). So 5 <= 5 <= (no importer). |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/trading` itself, pinned L5 (`-> connectors.* + agents.financial_expert`), which `ta` now composes alongside the expert. |

### The target modules — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `agents.financial_expert` | 5 (`integrations` L5 `:22`/`:457`/`:497`, `agents.watchers` L5 `:879`, `ta` L3, `finance` L4, core L1, `market_data` L2) | 4 (`tools/ta` `:135`; plus `agents/partner/runtime_live` L5 `:2735`, `finance/commands` L5 `:842`, `tools/trading` L5 `:39`, `cmdline/commands/trade` L7 `:14`) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. It composes its own L5 organs (the integrations package, the watchers organ). |
| `tools.trading` | 5 (`agents.financial_expert` `:39`, `connectors.exness` `:580`/`:772`, `connectors.base` `:588`, `connectors.mt5_bridge` `:769`, `agents.execution` `:765`/`:782`, `agents.market_read` `:990`, `agents.setups` `:997`/`:1004`, `agents.forecast` `:1010`, `agents.judgment` `:1017`/`:1024`, `agents.trade_audit` `:1030`, `agents` `:828`, `finance.trading_desk` L4, core/storage/accounts L1/L2) | 4 (`tools/ta` `:903` — its ONLY static importer) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. It is itself an L5-pinned composition surface (`-> connectors.* + agents.financial_expert`) and composes a dozen L5 modules. |
| `agents` (package) | 5 (organ re-export surface) | — (no static importer in the diagnose scan) | Stays L5; the `:135` line attributes to the financial_expert submodule, not the package. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/ta`) | 23 → **21**: the 2 ta lines removed, **0 added** ✓ |
| B. Chain: the financial_expert target → L4 | 23 → **26**: 1 removed, **4 ADDED** — the expert strands its own L5 imports: `integrations` (`:22`/`:457`/`:497`), `agents.watchers` (`:879`). |
| C. Chain: the trading target → L4 | 23 → **37**: 1 removed, **15 ADDED** — trading strands its own L5 imports: `agents.financial_expert` (`:39`), `connectors.exness` (`:580`/`:772`), `connectors.base` (`:588`), `connectors.mt5_bridge` (`:769`), `agents.execution` (`:765`/`:782`), `agents` (`:828`), `agents.market_read` (`:990`), `agents.setups` (`:997`/`:1004`), `agents.forecast` (`:1010`), `agents.judgment` (`:1017`/`:1024`), `agents.trade_audit` (`:1030`). |
| D. Chain: both targets → L4 | 23 → **39**: 2 removed, **18 ADDED** — B + C combined (the `:39` trading→expert line drops out once both are L4, so 4 + 15 − 1 = 18). |
| E. Chain: both targets + trading's L5 imports → L4 | 23 → **527**: 8 removed, **512 ADDED** — re-layering the agents organ strands every agents module's L5 reaches (partner runtime, games, books, search, wisdom, connectors, missions, tools.* — the full organ), the same demolition slice 123 measured for the agents organ chain (+510). Two of the 8 "removed" lines are not fixes at all: the `cognition/surfaces.py` L3 → L5 lines (`:178` upgrade_queue, `:491` improvement) only leave the list because the chain re-layers their targets to L4. |

Every target-down variant fails mechanically: both targets compose
their own L5 organs, so pinning either down strands its intra-organ
imports — and the full chain is a demolition (slice 119's lesson, at
organ scale, again). The composer pin wins on mechanics alone; no
role-vs-mechanics judgement is needed for the target side. (Slice
120's mechanically-clean-but-role-rejected chain and slice 122's
single-leg-clean chain do not arise here: no target-down variant is
even mechanically clean.)

- **Move the consumed pieces down.** The `:135` name IS the organ
  (`FinancialExpert`, `agents/financial_expert.py:426`); the `:903`
  names ARE the trading tool's gate state (private helpers defined
  only in `tools/trading.py`). There is no lower-layer home for
  either; moving them is moving the organ / splitting the tool.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide grep for each definition — see the
  per-line evidence).
- **Inject the expert / the gates into the tools.** Rejected: the
  tools registry loads `tools/ta` dynamically by dotted name; there
  is no L5 caller in the path to inject from. Threading either
  through the registry would move the L5 import into the L4
  registry (a new violation there). The slice-112 `frame=`
  precedent does not transfer: the framer had exactly one L5
  production caller; here there is none on the tool path.
- **Split the module** (move the backtest/status actions into a new
  L5 module, leaving the rest at L4). Rejected as vacuous: the file
  is one `register` with seven actions over the same ta organ — the
  backtest and status actions ARE the module's face over the expert
  and the trading gates; a split would be a rename for the same
  outcome as one pin.
- **Pin `tools/ta` below L5.** Fails on its own imports
  (`max_imported` 5 via the two L5 legs).
- **Re-pin any other module.** No other pin was changed; the
  remaining 21 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.ta` → 5, in the T1.6 agent-composition block after `tools.identity_standalone`); new `test_tools_ta_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 139 → 140 (both mentions). |
| `docs/CAPS_SWEEP_SLICE124.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 139 → 140 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_tools_ta_composition_pin` asserts the
composition contract: the pin value (`tools.ta` 5, the `tools`
package still L4, `agents.financial_expert` still L5,
`tools.trading` still L5, the `agents` package still L5, `ta`
still L3), the module still statically imports both targets (the
pin re-layers the composer, it does not remove the composition),
both legs still run through the same FakeRegistry drive as the
probes against an isolated `NM_HOME` (status `ok True` with the
honest no-db gates error and `live_inert True`; backtest raising
the expert's own `SentinelError` "market data unreachable" with the
bar fetch patched at the `get_ohlcv` network boundary), and the
tools registry still loads the module dynamically by dotted name
(`registry.py:3636` `"ta"`, via `registry.py:3452`).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `6e900882`
  (`~/workspace/cap-sweep-scratch/s124/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).
- **One ruff correction, not a code issue**: the first draft nested
  a `with mock.patch.object(...)` around a
  `with self.assertRaises(...)` (SIM117). The test now combines
  them into one parenthesised `with` with two contexts (the shape
  already used elsewhere in the suite, e.g.
  `tests/test_cli_stream.py:189`); ruff is back to the pre-existing
  3 errors.
- **One probe note**: the backtest leg is driven with the bar fetch
  patched at the `get_ohlcv` network boundary rather than live —
  this cell has no exchange egress (sandbox DNS), and the
  unpatched chain would walk every keyless source with a 20 s
  timeout each. The patch simulates "exchange unreachable", which
  is exactly what happens here anyway; the expert's own
  `MarketDataError` → `SentinelError` mapping is exercised for
  real, and the import/construction/`_load_bars` execution is what
  the leg proves.

## Before / after

### `tests/test_layering.py` (18 tests → 19 tests)

| test | before (base `6e900882`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 23 violations | FAIL — **21 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_ta_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 16 tests | PASS | PASS |

Before: 16 passed / 2 failed. After: 17 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 2
deleted ta lines — `tools/ta.py:135`, `tools/ta.py:903` — and
nothing else. No new pair appears. `test_no_upward_imports` still
fails — the remaining 21 are class-(b) debt, reported explicitly,
not claimed passing.

### Neighbours (9 files, 231 tests → 232)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 231 | 232 (+1 new test) |
| passed / failed / skipped | 227 / 3 / 1 | **228 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

Note: the first neighbours after-run was killed by a runtime
restart mid-run (session `proc_dcfd1e4309cd`: the log was empty,
`neighbours_after.txt` 0 bytes, no junitxml written); the worktree
was verified intact afterwards (only the two intended
modifications) and the run was re-executed cleanly — the numbers
above are from the re-run.

### Own test files of the touched modules (2 files)

`test_ta_standalone.py` (imports `nomorals.tools.ta`) and
`test_gapfix_ta_adaptive.py` — the ta tool's own test files.

| | before | after |
|---|---|---|
| collected | 0 (collection error) | 0 (collection error, identical) |
| error | `ModuleNotFoundError: No module named 'pandas'` (both files) | **identical** |

Both files fail collection in this venv because `pandas` is not
installed — pre-existing environmental, not a slice effect (the
task flagged it in advance). The ta legs are proven live another
way: the probes below and the new pin test drive both legs
(`ta_status` for real, `ta_backtest` through the expert with the
bar fetch patched at the network boundary). No other test file
imports `nomorals.tools.ta` (the three files a loose grep
suggested — `test_batchd_autonomy_repairs.py`,
`test_gapfix_proactive_fallback.py`,
`test_tools_autonomy_failures.py` — import
`nomorals.tools.autonomy as ta`, a false positive).

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.ta` 5, `nomorals.tools` 4,
`nomorals.agents.financial_expert` 5, `nomorals.tools.trading` 5,
`nomorals.agents` 5, `nomorals.ta` 3. `MODULE_PINS`: 140.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `ta_status(probe=False)` → ok, `live_gates` =
  `{'live_enabled': False, 'error': 'SentinelError: no database in
  this context — gates unreadable, live treated as inert',
  'live_inert': True}`, `evidence.records` 0 — the `:903` leg still
  runs.
- `ta_backtest(symbol="BTC/USDT", record_evidence=False)` with the
  bar fetch patched → `SentinelError: market data unreachable for
  BTC/USDT [crypto]` — the `:135` leg still runs (see the probe
  note above).
- `register` attaches all 7 tools (`ta_backtest`,
  `ta_indicators`, `ta_risk`, `ta_lessons`, `ta_meta`,
  `ta_evidence`, `ta_status`).
- Full probe script: `~/workspace/cap-sweep-scratch/s124/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5 and `MODULE_PINS` 139 → 140).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–123 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down; the one new
  SIM117 from the first draft of the test was fixed, see above).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s124/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s124/tmp`.

- Exit code: **0**, single attempt, ~255 s (~4.2 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 88.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s124/doctor.log`.

## Leftovers

### Remaining violations: 21 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/ta` subgroup is 2/2 closed. The
remaining 16 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 123's grouping minus this
subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: either of the 2-line groups
(`visuals_standalone`, `economy_jobs`) — each is one importer, one
or two organs, one decision, the same shape as this slice — then
the 12 singletons.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 21 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the ta pin — left for a census slice. (This slice's 1 new test
  widens the gap by 1, as slice 112's 1 new test did by 1.)
- Pre-existing behaviour note (out of scope, not a layering issue):
  `test_ta_standalone.py` / `test_gapfix_ta_adaptive.py` cannot be
  collected in this venv (no `pandas`) — the ta organ's own suites
  need a pandas-bearing venv to run here; on the user's box they
  run. The pin test + probes cover the two changed seams instead.

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_ta_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 139 → 140 (both mentions).
- `docs/CAPS_SWEEP_SLICE124.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s124/` —
  `upward_violations_before.txt` (23, base),
  `upward_violations_after.txt` (21),
  `neighbours_before.txt` / `neighbours_before.xml` (231: 227/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (232: 228/3/1),
  `owntests_before.txt` / `owntests_after.txt` (both: collection
  error, no pandas),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin ta 23 -> 21, 0 added; B financial_expert
  alone 23 -> 26, +4; C trading alone 23 -> 37, +15; D both
  targets 23 -> 39, +18; E full chain 23 -> 527, +512),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (18 tests: 16/2),
  `layering_after.txt` / `layering_after.xml` (19 tests: 17/2),
  `layering_final.xml` (19 tests: 17/2 — re-run after the SIM117
  fix, identical tally),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `6e900882` used for the fail-on-base
  check of the new test).
