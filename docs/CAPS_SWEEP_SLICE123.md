# Caps sweep — slice 123: the agents.notifier subgroup (3 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–122
worked them down to **26**, all class (b). This slice resolves the
`agents.notifier` subgroup — all 3 of its lines, against the one
target organ `nomorals.agents.notifier` reached from TWO importers
(`legal/tools.py` ×2 + `tools/identity_standalone.py` ×1) — by
pinning BOTH composed importer modules at L5, the T1.6 shape (slice
116 stream pin, slice 117 finance pin, slice 118 core_surfaces pin,
slice 119 craft pin, slice 120 sync pin, slice 121 federated_search
pin, slice 122 power pin). The violation count drops 26 → **23**.
No production file was changed: the fix is two pin adjudications in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
18 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s123`, base `117062fe` (slice 122
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s123/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s123/upward_violations_before.txt`):
   **26 unique lines** (27 lines in the file: one header line). The 3
   notifier lines are at `legal/tools.py:93`, `legal/tools.py:115`
   and `tools/identity_standalone.py:187` — the same violations
   slice 109/116 listed, line numbers confirmed at base (they were
   not recorded per-line in the slice 116 table; note slice 109
   recorded only the `:115` legal line in its table — the `:93` leg
   is the second tick tool, same shape).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER IMPORTER, as the task required for this
   two-importer subgroup — and found both legs are genuine
   composition, not mechanical reaches (see below), so one pin per
   importer covers all three lines. The split-decision question was
   asked and answered with evidence per importer, not assumed.
4. Simulated the pins in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–122
   shape): 26 → 23, exactly the 3 notifier lines removed, 0 added.
   Each pin was also simulated alone (A1: legal only, 26 → 24;
   A2: identity only, 26 → 25), and the target-down alternatives
   were simulated the same way (see below).
5. Implemented the pins, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 3 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `legal/tools.py:93` | `nomorals.agents.notifier` | `Notifier` (in `__legal_portfolio_tick__`) |
| 2 | `legal/tools.py:115` | `nomorals.agents.notifier` | `Notifier` (in `__legal_regulatory_tick__`) |
| 3 | `tools/identity_standalone.py:187` | `nomorals.agents.notifier` | `Notifier` (in `__identity_expiry_tick__`) |

Note on the shape: unlike the power slice, these are LAZY imports —
each lives inside its scheduler tick tool function, not at module
top level (`:93` inside the portfolio tick, `:115` inside the
regulatory tick, `:187` inside the identity expiry tick). The
test's scan walks the whole AST, so laziness does not exempt them —
and it should not: the layering rule is about the dependency, not
the import site. The pin states the dependency's level either way.
All three legs have the identical call shape:
`Notifier(context)` passed as `notifier=` to a `run_*_tick_once`
that calls `notifier.publish(...)` when something is due — the
ticks' whole job is publishing through the notifier.

## Per-importer decisions, with evidence

### Line 1 + line 2 (`:93` / `:115`, the two legal ticks) — PIN `legal/tools` at L5

The module is the brain's front door over the legal organ plus the
two scheduler-internal tick tools the daily jobs fire. The
portfolio tick composes `Notifier(context)` with
`run_portfolio_tick_once` from `legal.jobs` (which publishes one
"Contract obligations need attention" note when obligations are
due), and the regulatory tick composes `Notifier(context)` with
`run_regulatory_tick_once` (one "Regulatory change" note per new
alert). `Notifier` is defined only in `agents/notifier.py:534`
(tree-wide grep: no other module defines a `Notifier` class, and
no lower-layer module consumes or re-exports it). The probe drives
both ticks against an isolated home: the portfolio tick returns
`ok True` with the seeded sample obligations, the regulatory tick
returns `ok True, alerts 0, fetcher_wired False` — both legs
constructed `Notifier(context)` and ran (a failed import would
raise outside the tick's try/except; a failed construction would
return `ok False`). There is no lower-layer home for the notifier
— it IS the agents organ's notification surface.

### Line 3 (`:187`, the identity expiry tick) — PIN `tools/identity_standalone` at L5

The module is the brain front door over the L1 identity organ
(`iddocs` over `IdentityService`) plus the expiry-reminder tick,
and the tick exists only to ping the owner through the notifier:
it composes `Notifier(context)` with
`run_identity_expiry_tick_once` from `identity.service` (which
publishes one "Identity documents expiring" note when documents
are due, deduped by the repeat window). Same consumed name, same
evidence: `Notifier` is defined only in
`agents/notifier.py:534`, no lower-layer home. The probe drives
the tick against an isolated `NM_HOME` (which the identity organ
honours): `ok True, due_count 0, notified False` on the fresh
home — the leg constructed and ran.

### The split question — asked per importer, answered the same way

This subgroup has one target organ from two importers, so a single
pin was NOT assumed honest for both: each importer was checked for
a mechanical reach (a lower-layer name reached through an L5
module) versus genuine composition, and each importer's own
imports AND its static importers were checked, since pinning an
importer can strand or newly violate ITS importers. The verdict is
the same for both, on the same evidence: each consumed name is
defined ONLY in the L5 notifier module, each leg is the tick's
reason to exist (the publish is the tick), and no leg has a
lower-layer home to re-point at or move down to. The two pins are
therefore the honest fix for all three lines — a split fix would
be two different spellings of the same wrong move (see the chain
simulations: every target-down variant adds violations).

### The composer pins — `legal/tools` → L5 and `tools/identity_standalone` → L5 (FIXED)

| Fact | `legal/tools` | `tools/identity_standalone` |
|---|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it "Devon's front door" for legal, and the two tick tools exist only to publish Notifier notes. Without that composition the ticks have no job. | Genuine L5 composition by role: its own docstring calls it the "brain front door" over identity.service, and the expiry tick exists only to ping the owner through the Notifier. Without that composition the tick has no job. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:18`), `legal.jobs` (L4, `:19`/`:94`/`:116`), `legal.chat` (L4, `:74`), `agents.notifier` (L5, `:93`/`:115`) — everything except the notifier is ≤ L4. | `core.policy` (L1, `:17`), `identity.service` (L1, `:18`/`:130`), `agents.notifier` (L5, `:187`) — everything except the notifier is L1. |
| Static importers (`min_importer`) | **None** — the tools registry loads it dynamically by dotted name (`registry.py:3835`, `import_module("nomorals.legal.tools")`). So 5 <= 5 <= (no importer). | Exactly one: `cmdline/commands/iddocs.py` (L7, `:41`, the `nm iddocs` CLI importing `handle_iddocs`). The tools registry loads it dynamically by dotted name (`registry.py:3658`, `"identity_standalone"`). So 5 <= 5 <= 7. |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). | 5 <= 5 <= 7 ✓ |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/backup`, pinned L5, which ALSO composes `agents.notifier` (`tools/backup.py:57/:96`) into its scheduler-internal tick tools. | Same T1.6 precedent, same `tools/backup` shape. |

### The pin-the-target-down alternative — TESTED, REJECTED (mechanically, every variant)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin both importers → L5 (the fix) | 26 → **23**: the 3 notifier lines removed, **0 added** ✓ |
| A1. Pin `legal/tools` → L5 only | 26 → **24**: the 2 legal lines removed, **0 added** ✓ |
| A2. Pin `tools/identity_standalone` → L5 only | 26 → **25**: the 1 identity line removed, **0 added** ✓ |
| B. Chain: the target module → L4 (`agents.notifier`) | 26 → **44**: 3 removed, **21 ADDED** — the notifier strands its own L5 imports: `agents.failures` (`:27`), `agents.alert_policy` (×11: `:717`/`:724`/`:1004`/`:1104`/`:2052`/`:2123`/`:2165`/`:2185`/`:2204`/`:2221`/`:2401`/`:2468`/`:2501`), `agents.report_candidate` (`:1005`/`:2402`), `autonomy.interruption` (`:1044`), `agents.features` (`:815`), `agents.render` (`:1433`), `agents.partner.brain_dispatch` (`:873`), `agents.partner.chat_modes` (`:1553`). |
| C. Chain: the organ package → L4 (`agents`) | 26 → **526**: 10 removed, **510 ADDED** — re-layering the whole agents organ strands every agents module's L5 reaches (partner runtime, games, books, search, wisdom, connectors, missions, tools.* — the full organ). Not a fix, a demolition. |

Every target-down variant fails mechanically: the notifier composes
its own L5 organ (alert policy, failures, brain dispatch, partner
chat modes), so pinning it down strands its intra-organ imports —
and the organ chain is catastrophic (slice 119's lesson, at organ
scale). The two composer pins win on mechanics alone; no
role-vs-mechanics judgement is needed for the target side.

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `agents.notifier` | 5 (`agents.failures` `:27`, `agents.alert_policy` ×13, `agents.report_candidate`, `autonomy.interruption` `:1044`, `agents.features` `:815`, `agents.partner.brain_dispatch` `:873`, `agents.render` `:1433`, `agents.partner.chat_modes` `:1553`, plus `social.chat.*` L4 / `focus.*` L2 / core L1) | 4 (`legal/tools` `:93`/`:115`, `tools/identity_standalone` `:187`) | No pin works alone: `max_imported` 5 > `min_importer` 4. Its other ~100 importers are L5 (`agents/*`, `tools/autonomy`, `tools/backup`, `finance/*`, `books/reading_engine`, `wisdom/chat_session`, `triggers/actions`, `workspace/inbox`) and L7 (`cmdline/commands/flight`, `cmdline/commands/wisdom`). A 2,600-line organ with a hundred L5 importers does not pin down to fix 3 lines. |
| `agents` (package) | 5 (re-export surface over the submodules) | — (no static importer in the diagnose scan) | Stays L5; the `:93`/`:115`/`:187` lines attribute to the notifier submodule, not the package. |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed name IS the
  organ (`Notifier`, `agents/notifier.py:534`). There is no
  lower-layer home for it; moving it is moving the organ.
- **Re-point at a lower-layer home.** No lower-layer home exists
  (tree-wide, `Notifier` is defined only in its L5 module — see
  the per-importer evidence).
- **Inject the notifier into the tools.** The tick functions DO take
  `notifier: Any = None` (duck-typed), so injection is mechanically
  possible at the function level — but there is no L5 caller in the
  registry path to inject from: the tools registry loads both
  modules dynamically by dotted name, and the scheduler that fires
  the tick tools is L4. Threading the notifier through the registry
  or the scheduler would move the L5 import into an L4 module (a
  new violation there). The slice-112 `frame=` precedent does not
  transfer: the framer had exactly one L5 production caller; here
  there is none on the tool path. (The L7 `nm iddocs` CLI imports
  `handle_iddocs`, not the tick — it is not a caller that could
  inject.)
- **Split either module** (move the tick tools into a new L5 module,
  leaving the main tool at L4). Rejected as vacuous for legal (the
  file is one `register` with the `legal` action plus the two ticks
  over the same legal jobs — the ticks ARE the module's scheduler
  face) and for identity (one `register` with `iddocs` plus the
  tick over the same identity service); in both cases a split would
  be a rename for the same outcome as one pin.
- **Pin either importer below L5.** Fails on its own imports
  (`max_imported` 5 via the notifier, for both).
- **Pin only one importer.** Mechanically clean (A1/A2 above) but
  leaves the other importer's lines in place — the subgroup is 3
  lines from two importers, and both pins are needed to close it.
  Each pin was verified alone first so the joint decision rests on
  two independently clean legs, not on the pair masking a bad leg.
- **Re-pin any other module.** No other pin was changed; the
  remaining 23 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 2 new pins + evidence comments (`nomorals.legal.tools` → 5, `nomorals.tools.identity_standalone` → 5, in the T1.6 agent-composition block after `tools.power`); new `test_legal_tools_composition_pin` and `test_tools_identity_standalone_composition_pin` (2 tests, pass — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 137 → 139 (both mentions). |
| `docs/CAPS_SWEEP_SLICE123.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 137 → 139 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new tests

`TestLayering.test_legal_tools_composition_pin` asserts the
composition contract: the pin value (`legal.tools` 5, the `legal`
package still L4, the `agents` package still L5, `agents.notifier`
still L5), the module still statically imports `agents.notifier`
(the pin re-layers the composer, it does not remove the
composition), both tick legs still run through the same FakeRegistry
drive as `tests/test_legal_standalone.py`'s
`test_brain_tool_actions_and_tick_tools` against an isolated
`NM_HOME` (portfolio tick `ok True` with an `alerts` key,
regulatory tick `ok True, alerts 0, fetcher_wired False`, the `caps`
action still ok), and the tools registry still loads the module
dynamically by dotted name (`registry.py:3835`).

`TestLayering.test_tools_identity_standalone_composition_pin`
asserts the same contract for the identity side: the pin value
(`tools.identity_standalone` 5, the `tools` package still L4,
`identity` still L1, `agents.notifier` still L5), the module still
statically imports `agents.notifier`, the tick leg still runs
through the same FakeRegistry drive as
`tests/test_identity_life_people_standalone.py`'s tick tests
against an isolated `NM_HOME` (tick `ok True, due_count 0,
notified False` on the fresh home), and the only static importer
is still the L7 `nm iddocs` CLI (which imports `handle_iddocs`),
with the registry loading the module dynamically by dotted name
(`registry.py:3658`).

- **Fail-on-base verified**: both new tests were run in a pristine
  base worktree at `117062fe`
  (`~/workspace/cap-sweep-scratch/s123/base-wt`, the modified test
  file copied in with only the two pin lines removed) — they FAIL
  there at the layer assertions (`layer_of_dotted` returns 4, not
  5: `AssertionError: 4 != 5` for both).
- **One probe correction, not a code issue**: the probe script first
  drove the portfolio tick against the default DB path, which is
  `~/.nomorals/legal/portfolio.db` regardless of `NM_HOME` — the
  seeded sample portfolio reports 12 alerts there. The legal test
  therefore patches `nomorals.legal.portfolio._DEFAULT_DB` to a
  tmp path so the drive never touches the real home, and asserts
  the shape (`ok`, `alerts` present) rather than the count, since
  the count is date-dependent (seeded obligations go due over
  time). The identity leg needs no patch: the identity organ
  honours `NM_HOME`.

## Before / after

### `tests/test_layering.py` (16 tests → 18 tests)

| test | before (base `117062fe`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 26 violations | FAIL — **23 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_legal_tools_composition_pin` | — (new; FAILS on base) | **PASS** |
| `test_tools_identity_standalone_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 14 tests | PASS | PASS |

Before: 14 passed / 2 failed. After: 16 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 3
deleted notifier lines — `legal/tools.py:93`, `legal/tools.py:115`,
`tools/identity_standalone.py:187` — and nothing else. No new pair
appears. `test_no_upward_imports` still fails — the remaining 23
are class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 229 tests → 231)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 229 | 231 (+2 new tests) |
| passed / failed / skipped | 225 / 3 / 1 | **227 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +2 passed are the two new tests. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched modules (12 files, junitxml)

`test_legal_standalone.py` (imports `nomorals.legal.tools`),
`test_legal_aid.py`, `test_legal_aid_failures.py`,
`test_legal_contracts_failures.py`, `test_legal_failures.py`,
`test_legal_regulatory_failures.py`, `test_legal_research.py`,
`test_legal_research_failures.py`, `test_legal_sweep.py` (the legal
organ suites), `test_identity_life_people_standalone.py` (imports
`nomorals.tools.identity_standalone`), `test_identity.py` (the
identity organ suite), `test_notifier_failures.py` (the notifier
organ suite).

| | before | after |
|---|---|---|
| collected | 341 | 341 |
| passed / failed / skipped | **341 / 0 / 0** | **341 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 341/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.legal.tools` 5, `nomorals.tools.identity_standalone` 5,
`nomorals.agents.notifier` 5, `nomorals.agents` 5,
`nomorals.legal` 4, `nomorals.tools` 4, `nomorals.identity` 1.
`MODULE_PINS`: 139.

Behaviour probes (all pass — the pins change no production code,
so these confirm the seams still run):
- `__legal_portfolio_tick__` → ok, `alerts` 12 (seeded sample
  obligations), `days` 14.0 — the `:93` leg still runs.
- `__legal_regulatory_tick__` → ok, `alerts` 0, `fetcher_wired`
  False — the `:115` leg still runs.
- `legal(action="caps")` → ok — the main action still runs.
- `__identity_expiry_tick__` → ok, `due_count` 0, `notified`
  False — the `:187` leg still runs.
- The registry still loads `nomorals.legal.tools` by dotted name
  (`import_module(...).register is register`) and lists
  `"identity_standalone"` for the same treatment.
- Full probe script: `~/workspace/cap-sweep-scratch/s123/probes.py`
  (before/after outputs identical except the expected layers 4 →
  5, `MODULE_PINS` 137 → 139, and the portfolio alert count, which
  is date-dependent — see the probe correction above).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–122 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s123/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s123/tmp`.

- Exit code: **0**, single attempt, ~259 s (~4.3 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 88.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–122.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s123/doctor.log`.

## Leftovers

### Remaining violations: 23 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `agents.notifier` subgroup is 3/3 closed. The
remaining 18 L4 → L5 lines, grouped for the next slices (from the
after-list, measured — matches slice 122's grouping minus this
subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 2-line groups (`ta`,
`visuals_standalone`, `economy_jobs`) — each is one importer, one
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
  green; it goes green only when the remaining 23 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the notifier pins — left for a census slice. (This slice's 2
  new tests widen the gap by 2, as slice 112's 1 new test did by 1.)
- Pre-existing behaviour note (out of scope, not a layering issue):
  `legal/portfolio.py:_DEFAULT_DB` is `~/.nomorals/legal/portfolio.db`
  regardless of `NM_HOME`, so the portfolio tick reads/writes the
  real home even in an isolated-home drive — the new legal pin test
  patches it to a tmp path. Worth a look by a later slice if the
  home-resolution seam is ever unified, but it changes no layering
  fact here.

## Files changed

- `tests/test_layering.py` — 2 new pins + comments; new
  `test_legal_tools_composition_pin` and
  `test_tools_identity_standalone_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 137 → 139 (both mentions).
- `docs/CAPS_SWEEP_SLICE123.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s123/` —
  `upward_violations_before.txt` (26, base),
  `upward_violations_after.txt` (23),
  `neighbours_before.txt` / `neighbours_before.xml` (229: 225/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (231: 227/3/1),
  `owntests_before.txt` / `owntests_before.xml` (341, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (341, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A both pins 26 -> 23, 0 added; A1 legal only 26 ->
  24, 0 added; A2 identity only 26 -> 25, 0 added; B notifier
  alone 26 -> 44, +21; C agents organ 26 -> 526, +510),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt` (one probe correction),
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_after.txt` / `layering_after.xml` (18 tests: 16/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `117062fe` used for the fail-on-base
  check of the new tests).
