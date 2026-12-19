# Caps sweep — slice 117: the finance/standalone.py subgroup (5 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–116
worked them down to **50**, all class (b). This slice resolves the
largest remaining importer, `finance/standalone.py` — all 5 of its
lines — with a mixed fix, one per line as slice 109 prescribed: the
one shared piece that can move down moves down, and the four lines
whose L5 dependency is genuine are resolved by re-drawing the pin
split (pin the composer at L5). The violation count drops 50 → **45**.
No other debt group was touched (not the other 40 L4 → L5 lines, nor
the 5 `cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s117`, base `39ce6639` (slice 116
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s117/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s117/upward_violations_before.txt`):
   **50 unique lines** (51 lines in the file: one header line). The 5
   finance/standalone lines are present at shifted numbers vs slice
   109 (`:171`, `:258`, `:438`, `:447`, `:483` — the `:171` line is
   unchanged; the others shifted +3/+3/+3 from slices 109/114 edits
   above them; same violations).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Staged the fix: the move first, re-measured (50 → 49, exactly the
   `:171` line removed, 0 added), then simulated the pin in memory
   against the moved tree (`simulate.py`, the slice-112–116 shape):
   49 → 45, exactly the 4 remaining finance lines removed, 0 added,
   pin rule checked per affected module.
4. Implemented move + pin, then proved behaviour unchanged with
   identity probes, all four composed legs run live, and before/after
   runs of the neighbour set and the touched modules' own test files.

## The 5 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `finance/standalone.py:171` | `nomorals.finance.alerts` | `AlertStore` (in `_counts_section`) |
| 2 | `finance/standalone.py:258` | `nomorals.integrations` | `naija_shopping` (in `_backends_section`) |
| 3 | `finance/standalone.py:438` | `nomorals.finance.alerts` | `evaluate_alerts` (in `run_alert_tick`) |
| 4 | `finance/standalone.py:447` | `nomorals.finance.digest` | `compose_weekly_digest` (in `run_digest_tick`) |
| 5 | `finance/standalone.py:483` | `nomorals.finance.commands` | `commands as chat` (in `run_ledger_cli`) |

## Per-line decisions, with evidence

### Line 1 (`:171`, `AlertStore`) — MOVE DOWN (FIXED)

| Fact | Evidence |
|---|---|
| The shared piece is L4-clean | `Alert` + `KIND_*` + `AlertStore` use only stdlib, `core.storeguard` (L1) and `finance.budgets.finance_store_path` (L4). No L5 use anywhere in the unit (verified by grep + the test's own scan of the new module: `max_imported` 4). |
| It belongs with the sibling stores | In `_counts_section` it sits beside `GoalStore` / `MandateStore` / `RecipientStore` — all L4 stores. The alert registry is a durable JSON registry of the same kind, not an agent-facing engine. |
| The move | New module `nomorals/finance/alert_store.py` (unpinned → L4) holding the unit verbatim; `alerts.py` re-exports it (`from .alert_store import ...`, `__all__` unchanged) so every existing importer keeps working; `standalone.py:171` re-points to `.alert_store`. |
| Pin rule at the new home | New module: `max_imported` 4 (via `.budgets`) <= 4 <= `min_importer` 5 (importers `alerts` L5, `standalone` L5 after the pin) ✓. |
| Behaviour | Identity probe: `alerts.AlertStore is alert_store.AlertStore is finance.AlertStore` (same for `Alert`, `KIND_*`). The `site="finance.alerts._load"` label is kept verbatim — it is pinned by `test_data_loss_family.py:55` and `test_finance_alerts_failures.py:81` — with a comment saying so. |

### Line 3 (`:438`, `evaluate_alerts`) — PIN (move-down rejected)

`evaluate_alerts` itself takes injected `price_fn`/`fx_fn`/`notify`
and calls no L5 module directly — but its *defaults* are the L5
dependency: `_default_fx_fn` calls `naija_shopping.get_fx_rate`
(L5, `alerts.py:303`), and the default is load-bearing:
`commands.py:309` calls `evaluate_alerts(notify=..., settings=...)`
with no `fx_fn`, and `run_alert_tick` passes `fx_fn=None` through.
Moving `evaluate_alerts` down would drag the default FX call with it
(the new L4 module would import `naija_shopping` — the same violation
relocated), or drop the default (a behaviour change for the callers
that rely on it). Rejected with that evidence; the pin covers it.

### Line 4 (`:447`, `compose_weekly_digest`) — PIN (move-down rejected)

`compose_weekly_digest` composes its text from L4 pieces but
*publishes it via `agents.notifier.Notifier`* (L5, `digest.py:116`)
as part of its contract — it returns `{"ok", "delivered", "text"}`
where `delivered` is False exactly when the Notifier publish failed.
Splitting compose-text (L4) from publish (L5) would push the Notifier
import into `run_digest_tick` in standalone — a new violation there.
The publish is the composition; it cannot move down. Rejected; the
pin covers it.

### Line 5 (`:483`, `commands`) — PIN (move-down rejected)

`run_ledger_cli` delegates the entire `nm ledger` CLI to the L5
chat-command module (`control_*` handlers, plus its own lazy
`accounts.vault`, `browser.service`, `connectors.exness`,
`agents.financial_expert`, `tools.ta`, `finance.overview` reaches —
`commands.py` `max_imported` 5). The CLI surface is composition by
definition; there is no lower-layer home for a chat-command
dispatcher. Rejected; the pin covers it.

### Line 2 (`:258`, `naija_shopping`) — PIN (move-down / re-point rejected)

The import is `from ..integrations import naija_shopping`, attributed
by the scan to the `integrations` *package* (L5) — and the only use is
a capability probe, `hasattr(naija_shopping, "FALLBACK_RATES")`, in
the backends section. Re-pointing at the submodule
(`import nomorals.integrations.naija_shopping`) would attribute to the
submodule — still L5, still a violation. Moving `FALLBACK_RATES`
(defined `naija_shopping.py:190`, consumed by `get_fx_rate` at `:257`)
down to a lower module just to dodge the scan would be artificial:
the constant's meaning is the engine's fallback behaviour, and the
probe is honestly a probe *of the L5 engine*. Rejected; the pin covers
it.

### The re-draw alternative — re-pin the targets down: MECHANICALLY IMPOSSIBLE

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `finance.alerts` | 5 (`agents.notifier` `:592`, `naija_shopping` `:303`) | 4 (standalone) | No pin works: every candidate layer fails `max_imported <= L <= min_importer` (diagnose.txt). |
| `finance.digest` | 5 (`agents.notifier` `:116`) | 4 (standalone) | Same — no pin works. |
| `finance.commands` | 5 (`agents.financial_expert` `:842`, `connectors.exness` `:824`, `finance.alerts` `:271`/`:456`, `finance.overview` `:220`) | 4 (standalone) | Same — no pin works. |
| `integrations.naija_shopping` | 5 (`naija_deals` `:1110`) | 5 | Already pinned 5; cannot pin down. |

Pinning any of them below L5 would require moving their L5 uses out
— a redesign of three modules, not a pin. (Once standalone pins to
L5, their `min_importer` rises to 5 and their existing L5 pins satisfy
5 <= 5 <= 5 — the pin *repairs* their pin rule instead of breaking
it; see the simulation table.)

### The composer pin — `finance/standalone` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it the "standalone surface" — one honest status read composing the stores, tick handlers delegating to the L5 evaluation/digest engines, the `nm ledger` CLI dispatching to the L5 chat-command module, and the backends section probing the L5 FX engine. Without those compositions the module has no job. |
| Own imports (`max_imported` 5) | `accounts.vault` (L2), `integrations.market_data` (L2), `finance.budgets/ledger/limits/goals/mandate/send` (L4), `finance.alerts/digest/commands` (L5), `integrations` (L5), `finance.alert_store` (L4, after the move). |
| Static importers (`min_importer` 5) | Exactly two, per the test's own scan: `finance.tools:772/773` (L5) and `cmdline.commands.finance_commerce:41` (L7, `nm ledger`). The `finance/__init__.py:117` re-export does NOT count — the scan attributes relative imports inside `__init__.py` to a phantom `nomorals.finance.__init__.standalone` target (the same quirk slice 116 noted for `stream`), so it is invisible to the scan; the full-scan simulation proves no new violation appears from it. |
| Pin rule | 5 <= 5 <= 5 ✓ (tight, like slice 115's `verify` 4 <= 4 <= 4). |
| Precedent | T1.6: `tools/finance` / `tools.autonomy` / `tools.stream` (slice 116) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

## What changed

| File | Change |
|---|---|
| `nomorals/finance/alert_store.py` | **New module** — `Alert`, `KIND_*`, `KINDS`, `AlertStore` moved verbatim from `alerts.py` (plus a docstring stating the L4 durable-registry role and the pinned `site` label). |
| `nomorals/finance/alerts.py` | Moved unit deleted (KIND_* 59–71, `Alert` + `AlertStore` 79–241); the four imports the unit owned (`json`, `dataclasses`, `Path`, `core.storeguard`) removed — all verified unused elsewhere in the file; re-export import from `.alert_store` added; `__all__` unchanged. |
| `nomorals/finance/standalone.py` | `:171` re-pointed `from .alerts import AlertStore` → `from .alert_store import AlertStore` + comment. No other production line changed. |
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.finance.standalone` → 5); `finance` LAYERS comment updated (standalone joins the pinned list); new `test_finance_standalone_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 131 → 132 (both mentions). |
| `docs/CAPS_SWEEP_SLICE117.md` | This doc. |

No shim, no duplication, no behaviour change. `MODULE_PINS` goes
131 → 132 entries; `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity noticed,
not fixed (out of scope): `finance/__init__.py` relative imports
resolve to phantom `nomorals.finance.__init__.*` targets in the
scan, so package re-exports are invisible to the layer check — the
same quirk slice 116 recorded for `stream`.

### The new test — and the one probe lesson it caught

`TestLayering.test_finance_standalone_composition_pin` asserts the
composition contract: the pin value (`standalone` 5, the finance
targets still L5, `alert_store` 4, package 4), the moved store is one
object on both sides of the re-export, standalone still statically
imports `alerts`/`digest`/`commands`/`integrations`/`alert_store`
(and its `AlertStore` import comes from `.alert_store`, not
`.alerts` — checked by AST over the `ImportFrom` nodes, not by
substring, per slice 115's probe lesson), and all four composed legs
still run offline on a tmp home (status FX probe + alerts count,
alert tick fires, digest composes, CLI dispatches with code 2 on a
bogus verb).

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `39ce6639`
  (`~/workspace/cap-sweep-scratch/s117/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5).
- **One probe lesson, not a code issue**: the standalone probe first
  asserted `finance_tools.finance_status is finance_status`, but
  `finance/tools.py` has no such attribute — it imports the status
  functions lazily inside its tool bodies (`from .standalone import
  finance_status as _status`). The probe now asserts the static
  import via AST instead, and the new test never made that mistake.

## Before / after

### `tests/test_layering.py` (10 tests → 11 tests)

| test | before (base `39ce6639`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 50 violations | FAIL — **45 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_finance_standalone_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 8 tests | PASS | PASS |

Before: 8 passed / 2 failed. After: 9 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 5
deleted finance/standalone lines — `:171` (alerts), `:258`
(integrations), `:438` (alerts), `:447` (digest), `:483` (commands)
at their base line numbers — and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 45 are class-(b)
debt, reported explicitly, not claimed passing. Staged: the move
alone took 50 → 49 (only `:171` removed); the pin took 49 → 45.

### Neighbours (9 files, 223 tests → 224)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 223 | 224 (+1 new test) |
| passed / failed / skipped | 219 / 3 / 1 | **220 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +1 passed is the new test. The slots flake
(`test_fresh_table_bets_and_spins_in_one_command`) did **not**
reproduce in either run this slice (it failed in slice 116's
before-run and passed alone at base), so no flake proof was needed.
No new failure was introduced.

### Own test files of the touched modules (14 files, junitxml)

`test_finance_standalone.py`, `test_finance_alerts_failures.py`,
`test_pass75_finance_alerts.py`, `test_finance_sweep.py`,
`test_finance_phase2.py`, `test_finance_ledger.py`,
`test_finance_tools_failures.py`, `test_finance_overview_failures.py`,
`test_finance_goals_failures.py`, `test_finance_trading_desk_failures.py`,
`test_integrations_sweep.py`, `test_shopping_godtier.py`,
`test_fx_convert.py`, `test_data_loss_family.py` (added: it pins the
`finance.alerts._load` site string the move carries verbatim).
`test_finance_commands.py` cannot be collected in this venv
(`ModuleNotFoundError: No module named 'pandas'` at its top level) —
pre-existing and environmental, the same as slice 109's `ta` files;
the `commands` module itself is proven live by the CLI leg in the new
test and the probes.

| | before | after |
|---|---|---|
| collected | 336 | 336 |
| passed / failed / skipped | 330 / 6 / 0 | **330 / 6 / 0 — identical** |

Identical failure names before and after (all pre-existing at base):
`test_pass75_finance_alerts` ×2 (job-payload tests),
`test_shopping_godtier.FxHelperTests` ×3 (cached/fallback FX),
`test_data_loss_family.test_music_save_success_has_no_warning`
(a music-draft test, unrelated to finance). Note: the after-run's
first attempt was killed by a runtime restart mid-run (no junitxml
written, dots to ~42%); it was re-run whole afterwards and the
numbers above are from the complete re-run.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.finance.standalone` 5, `alerts`/`digest`/`commands`/
`overview`/`tools` 5, `alert_store` 4, `finance` 4,
`integrations.naija_shopping` 5. `MODULE_PINS`: 132.

Behaviour probes (all pass — the move is verbatim and the pin changes
no production code, so these confirm the seams still run):
- Identity: `AlertStore`/`Alert`/`KIND_FX_RATE` identical via
  `alert_store`, `alerts`, and the package `__init__`.
- `finance_status(settings=tmp)` → ok, FX `approximate_fallback_when_offline`
  True, `counts.alerts` 0 — the `:261` and `:174` legs still run.
- `run_alert_tick` on a seeded BTC alert with injected price/fx →
  `fired` 1 — the `:441` leg still runs.
- `run_digest_tick` → ok, "weekly money digest" in text — the `:450`
  leg still runs.
- `run_ledger_cli(["bogus"])` → code 2 + "nm ledger"; `["log", "5k",
  "on", "food", "mama", "put"]` → code 0 + "₦5,000" — the `:486` leg
  still runs through the L5 commands module.
- Full probe script: `~/workspace/cap-sweep-scratch/s117/probes.py`
  (one probe correction, not a code issue — see above).

### Ruff on touched files

- Before (base blobs of `standalone.py`, `alerts.py`,
  `test_layering.py`): **6 errors** — `alerts.py` I001 + SIM118,
  `standalone.py` I001, `test_layering.py` SIM108 ×2 + SIM102 ×1
  (all pre-existing).
- After: **6 errors, identical set** — the SIM118 moved to
  `alert_store.py` with the moved `Alert.from_dict` code; the other
  five are unchanged (shifted line numbers only). One intermediate
  state had a 7th error (a new I001 in the new test's local import
  block); fixed with `ruff check --fix --select I001`, which only
  reformatted that block's multi-line import.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s117/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s117/tmp`.

- Exit code: **0**, single attempt, ~233 s (~3.9 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 89.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–116.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s117/doctor.log`.

## Leftovers

### Remaining violations: 45 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The finance/standalone subgroup is 5/5 closed. The
remaining 40 L4 → L5 lines, grouped for the next slices (from the
after-list):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/core_surfaces.py` | 4 | One organ (`context` + `context.sections`/`engine`) — pin-or-split candidate, same shape as this slice. |
| `tools/craft.py` | 4 | One organ (`craft` + `coverage`/`temporary`/`run`) — same shape. |
| `tools/sync.py` | 4 | One organ (`sync` + `sync.jobs`) — same shape. |
| `tools/federated_search.py` | 4 | Four organs (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) — less coherent; split by organ or take per-organ. |
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 4-line single-organ groups
(`core_surfaces`, `craft`, `sync`) — each is one importer, one organ,
one decision, the same shape as this slice and slice 116.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 45 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part of
  the finance pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)
- `test_finance_commands.py` cannot be collected in this venv (no
  `pandas`) — pre-existing environmental; the `commands` module is
  proven live by the CLI leg, not by that file.

## Files changed

- `nomorals/finance/alert_store.py` — new module (moved store half).
- `nomorals/finance/alerts.py` — moved unit deleted + re-export; 4
  dead imports removed.
- `nomorals/finance/standalone.py` — 1 import re-pointed + comment.
- `tests/test_layering.py` — 1 new pin + comments; `finance` LAYERS
  comment; new `test_finance_standalone_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 131 → 132 (both mentions).
- `docs/CAPS_SWEEP_SLICE117.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s117/` —
  `upward_violations_before.txt` (50, base),
  `upward_violations_after.txt` (45),
  `violations_after_move.txt` (49, staged),
  `layering_before.txt` / `layering_after.txt`,
  `neighbours_before.txt` / `neighbours_before.xml` (223: 219/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (224: 220/3/1),
  `owntests_before.txt` / `owntests_before.xml` (312, 5 failures),
  `dataloss_before.txt` / `dataloss_before.xml` (24, 1 failure),
  `owntests_after.txt` / `owntests_after.xml` (336, 6 failures —
  identical names to the two before-runs combined),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `move_alert_store.py` (the alerts.py surgery script),
  `simulate.py` / `simulate_out.txt` (pre-edit full-scan simulation:
  49 → 45, exactly the 4 lines removed, 0 added),
  `dump_violations.py`, `probes.py` / `probes_out.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof), `doctor.log`, `nm_home/`
  (fresh doctor home), `base-wt/` (pristine-base worktree at
  `39ce6639` used for the fail-on-base check of the new test).
