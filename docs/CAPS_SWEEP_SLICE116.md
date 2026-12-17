# Caps sweep — slice 116: pin the stream tool as an L5 composition surface (5 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–115
worked them down to **55**, all class (b). This slice takes the
L4 → L5 bulk (50) and resolves its largest single coherent subgroup:
the 5 violations from `tools/stream.py`, all against the one target
organ `nomorals.stream`, by pinning the composed tool module at L5 —
the T1.6 shape. The violation count drops 55 → **50**. No production
file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md` and one stale comment corrected by the pin). No
other debt group was touched (not the other 45 L4 → L5 lines, nor
the 5 `cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s116`, base `979b6e23` (slice 115
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s116/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s116/upward_violations_before.txt`):
   **55 unique lines** (56 lines in the file: one header line). The
   L4 → L5 bulk is exactly the 50 slice 109 listed — confirmed, not
   trusted blindly (two line numbers shifted vs slice 109:
   `finance/standalone.py:255` → `:258` and `tools/devon_os.py:49`
   → `:52`, from slices 109/114 edits above them; same violations).
2. Classified all 50 by importing module AND by target organ (full
   table below — the map for later slices).
3. Diagnosed the picked subgroup with the test's own scan functions
   (`pin_check.py`, `diagnose.txt`): for every candidate module its
   static `nomorals` imports (with layers), its `max_imported`, and
   every static importer (with layer). A pin was accepted only if it
   satisfies the test's own rule — `max_imported <= L <=
   min_importer_layer` — and the full scan with the pin applied was
   run before editing to prove zero new violations (`simulate.py`:
   55 → 50, exactly the 5 stream lines removed, 0 added).
4. Alternatives (pin the targets down, split `tools/`, inject,
   move down, re-point) were tested per item and rejected with
   evidence (see below).

## The full 50-item classification table

### By importing module (24 modules)

| Importing module | Lines | Target organ(s) |
|---|---|---|
| `tools/stream.py` | 5 | `stream` (`_poll` 1, `dashboard_client` 2, `phone_client` 2) |
| `finance/standalone.py` | 5 | `finance` (`alerts` 2, `digest` 1, `commands` 1), `integrations` 1 |
| `tools/core_surfaces.py` | 4 | `context` (`context` 1, `context.sections` 2, `context.engine` 1) |
| `tools/craft.py` | 4 | `craft` (`coverage`, `temporary`, `craft`, `run`) |
| `tools/federated_search.py` | 4 | `search.federated`, `search.status`, `books.library`, `wisdom.corpus` |
| `tools/sync.py` | 4 | `sync` (package 3), `sync.jobs` 1 |
| `tools/power.py` | 3 | `power` (`config`, `jobs`, `monitor`) |
| `community/economy_jobs.py` | 2 | `agents.group_rhythm`, `agents.routine_jobs` |
| `legal/tools.py` | 2 | `agents.notifier` 2 |
| `tools/ta.py` | 2 | `agents.financial_expert`, `tools.trading` |
| `tools/visuals_standalone.py` | 2 | `visuals.standalone` 2 |
| `social/chat/packs.py` | 1 | `games.onboarding` |
| `tools/codews.py` | 1 | `codews` |
| `tools/commitments_standalone.py` | 1 | `tools.scheduling` |
| `tools/devon_os.py` | 1 | `os.snapshots` |
| `tools/health_standalone.py` | 1 | `health.service` |
| `tools/hub_server.py` | 1 | `hub.server` |
| `tools/identity_standalone.py` | 1 | `agents.notifier` |
| `tools/integrations.py` | 1 | `integrations` (`expose`) |
| `tools/mesh.py` | 1 | `mesh` |
| `tools/models_provision.py` | 1 | `agents.partner.runtime_meta` |
| `tools/offline.py` | 1 | `agents.offline_host` |
| `tools/shows.py` | 1 | `tools.autonomy` |
| `tools/travel.py` | 1 | `travel.control` |

### By target organ (13 organs)

| Target organ | Lines | Importers |
|---|---|---|
| `stream` | 5 | `tools/stream` 5 |
| `finance` (`alerts`/`digest`/`commands`) | 4 | `finance/standalone` 4 |
| `context` | 4 | `tools/core_surfaces` 4 |
| `craft` | 4 | `tools/craft` 4 |
| `sync` | 4 | `tools/sync` 4 |
| `power` | 3 | `tools/power` 3 |
| `agents.notifier` | 3 | `legal/tools` 2, `tools/identity_standalone` 1 |
| `search`/`books`/`wisdom` | 4 | `tools/federated_search` 4 |
| `agents.*` (other: `group_rhythm`, `routine_jobs`, `financial_expert`, `partner.runtime_meta`, `offline_host`) | 5 | `community/economy_jobs` 2, `tools/ta` 1, `tools/models_provision` 1, `tools/offline` 1 |
| `tools.*` (pinned: `scheduling`, `autonomy`, `trading`) | 3 | `tools/commitments_standalone` 1, `tools/shows` 1, `tools/ta` 1 |
| `visuals.standalone` | 2 | `tools/visuals_standalone` 2 |
| `integrations` (`naija_shopping`, `expose`) | 2 | `finance/standalone` 1, `tools/integrations` 1 |
| Singletons (`games.onboarding`, `codews`, `os.snapshots`, `health.service`, `hub.server`, `mesh`, `travel.control`) | 7 | one importer each |

Totals check: 5+5+4+4+4+4+3+2+2+2+2+13×1 = 50 by importer;
5+4+4+4+4+3+3+4+5+3+2+2+7 = 50 by organ.

## The subgroup picked, and why

**`tools/stream.py` — all 5 lines.** It is the largest subgroup on
both axes at once: it ties `finance/standalone.py` for the most
lines from one importing module (5), and it is the largest
single-target-organ group (all 5 against `nomorals.stream` — the
only organ whose whole bulk comes from one importer). It is also
the most coherent: one importer, one organ, one fix (one pin).
`finance/standalone.py` also has 5 lines but spans 4 target organs
(`finance.alerts`, `integrations`, `finance.digest`,
`finance.commands`), so it needs at least two different fixes and
is two subgroups, not one. The next-largest single-organ groups
(`context`, `craft`, `sync` — 4 lines each, one importer each) are
the natural next slices.

The 5 lines:

| # | Source (file:line) | Target | Imported names |
|---|--------------------|--------|----------------|
| 1 | `tools/stream.py:69` | `nomorals.stream.phone_client` | `mint_stream_grant` |
| 2 | `tools/stream.py:106` | `nomorals.stream._poll` | `max_drain_depth`, `page_limit` |
| 3 | `tools/stream.py:130` | `nomorals.stream.dashboard_client` | `DashboardClient`, `render_phone_answer` |
| 4 | `tools/stream.py:177` | `nomorals.stream.phone_client` | `TokenExpired`, `TokenInvalid` |
| 5 | `tools/stream.py:185` | `nomorals.stream.dashboard_client` | `DashboardClient` |

## Per-module diagnosis and fix

### `tools/stream.py` → pin at L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring states "This tool is the production caller for both clients" — it orchestrates `DashboardClient` + the SSE phone client + the `_poll` knobs across its four actions (`status`/`dashboard`/`events`/`watch`). The dashboard and watch actions exist only to drive those clients against the stream server; without them the tool has no job. |
| Own imports (`max_imported` 5) | `core.logging_setup` (L1, `:39`), `core.http` (L1, `:82`), `os.timeline` (L2, `:98` — pinned L2 in slice 114), `stream.phone_client` (L5, `:69`/`:177`), `stream._poll` (L5, `:106`), `stream.dashboard_client` (L5, `:130`/`:185`). |
| Static importers (`min_importer` 7) | Exactly one: `cmdline.commands.stream:116` (L7, `nm stream` — `from ...tools.stream import run_stream`). The tools registry loads it dynamically by dotted name, never by static import. |
| Pin rule | 5 <= 5 <= 7 ✓ |
| Precedent | T1.6: `tools.deals` / `tools.games` / `tools.services` / `tools.trading` etc. — agent-composed tool modules pinned at L5 in `MODULE_PINS`; the `KNOWN_VIOLATIONS` comment states the pins ARE the foundation-vs-composition split, enforced by the test. Also slice 113's `tools.trainruns` → L5 (thin re-export, registry-loaded by name, no static importers). |
| Ruling | **Pin `nomorals.tools.stream` → 5.** One pin resolves all 5 lines (L4 → L5 becomes L5 → L5, same layer). Simulation before editing: 55 → 50, exactly the 5 stream lines removed, 0 added. |

### The stream targets — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `stream._poll` | `core.limits` + `core.logging_setup` (L1) → 1 | `tools.stream` (L4), `stream.hub` (L5), `stream.server` (L5) → 4 | Core-only leaf; pinnable at 2/3/4 — but not pinned (see below). |
| `stream.phone_client` | stdlib only → 0 | `tools.stream` (L4 ×2), `stream.dashboard_client` (L5) → 4 | Stdlib-only leaf; pinnable at 2/3/4 — but not pinned (see below). |
| `stream.dashboard_client` | `.phone_client` (L5) → 5 | `tools.stream` (L4 ×2) → 4 | **No pin works alone**: `max_imported` 5 > `min_importer` 4, so every candidate layer fails the pin rule. Only pinnable as a chain after `phone_client` pins down (then `max_imported` 4 → L4, or 1 → L1). |
| `stream` (package) | L5 organ (`hub`/`server`/`sse`/`errors`/`dashboard_client` re-export surface) | `cmdline.commands.stream` (L7) | Stays L5; not a candidate. |

### What was NOT done (tested, rejected)

- **Pin the three stream clients down as a chain** (`phone_client`
  → L1, `_poll` → L1, `dashboard_client` → L1 — the rule holds for
  each link once the chain is applied). Verified mechanically
  possible, rejected on role: it would re-layer the stream organ's
  own grant-enforcing SSE clients as kernel leaves, letting any
  layer import them, and it misstates what they are — they are the
  stream organ's clients (HMAC grants, the four dashboard jobs, the
  SSE protocol), not foundation primitives. The composition pin
  states the true fact (the tool composes the organ) with a 1-pin
  change instead of re-layering the organ. The chain also touches
  three modules outside the subgroup's importer for the same 5
  lines; the single pin is the minimal coherent fix.
- **Split `tools/` into foundation vs composition halves.** That is
  the slice-109 redesign in full; the pin IS that split for this
  module, enforced through `MODULE_PINS` (the `KNOWN_VIOLATIONS`
  comment's own words). A physical split of the package is a
  package move, out of scope for one slice.
- **Inject the clients into the tool.** Rejected: the tool is
  invoked by the tools registry by dotted name; there is no L5
  caller in the path to inject from. Threading the clients through
  the registry would move the L5 import into the L4 registry (a new
  violation there) or churn the registry's calling convention for
  one tool. The slice-112 `frame=` precedent does not transfer: the
  framer had exactly one L5 production caller; here there is none.
- **Move the clients down out of `stream/`.** Rejected: they belong
  to the stream organ (the server answers the four dashboard jobs
  for `DashboardClient`; the phone client speaks the server's SSE
  protocol). Moving them out is a package move for no benefit.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name: `DashboardClient` / `mint_stream_grant` /
  `TokenExpired` / `TokenInvalid` / `max_drain_depth` /
  `page_limit` are defined only in the L5 stream modules
  (tree-wide grep; the same-name candidates in slice 109 do not
  apply here).
- **Pin `tools/stream` below L5.** Fails on its own imports
  (`max_imported` 5 via the stream organ).
- **Re-pin any other module.** No other pin was changed; the
  remaining 50 violations and the 6 frozen dynamic imports are
  untouched.

Note on `diagnose.txt`: the `nomorals.stream` *package* report in
the diagnose script is an artifact of that script (it passed
`("stream",)` as the module parts for the package `__init__`, so
relative imports resolved against the top level and showed phantom
`nomorals.errors` / `nomorals.server` / `nomorals.sse` /
`nomorals.dashboard_client` targets). The test's own
`scan_layering` handles `__init__` correctly and the package stays
L5, untouched — the package report was discarded, not relied on.
The submodule reports (`_poll`, `dashboard_client`,
`phone_client`, `tools.stream`) are regular modules and are
unaffected by that artifact.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.stream` → 5, in the T1.6 agent-composition block); 1 stale comment corrected (the slice-114 `os.timeline` pin comment said its static importers were "the stream tool (L4)" — now L5, so the pin rule reads 2 <= 2 <= 5); new `test_tools_stream_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 130 → 131 (both mentions). |
| `docs/CAPS_SWEEP_SLICE116.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 130 → 131 entries; `KNOWN_VIOLATIONS` stays 21
pairs; `KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test — and the two probe lessons it caught

`TestLayering.test_tools_stream_composition_pin` asserts the
composition contract: the pin value (`tools.stream` 5, the stream
organ still L5), the tool still statically imports all three stream
submodules (the pin re-layers the composer, it does not remove the
composition), the status action still runs through the `_poll` leg
(honest "down" + `page limit:` / `drain depth:` lines), and the only
static importer is still the L7 CLI surface.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `979b6e23`
  (`~/workspace/cap-sweep-scratch/s116/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5).
- **First draft failed after the fix — a probe lesson, not a code
  issue**: it asserted `"page limit: unlimited"`, but the registered
  cap defaults are `page_limit() == 1000`, `max_drain_depth() ==
  50` (the `or 'unlimited'` branch only fires when the cap is 0).
  The test now asserts the reply shape (`"page limit:"` /
  `"drain depth:"` present), not the numbers. The same correction
  was made in the standalone probe script, which first asserted the
  dashboard leg returns `"dashboard failed:"` — it does not:
  `DashboardClient.run_four_jobs()` renders the honest per-job
  "Couldn't reach …" phone answer when the server is down. Both
  probes now assert the real behaviour.

## Before / after

### `tests/test_layering.py` (9 tests → 10 tests)

| test | before (base `979b6e23`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 55 violations | FAIL — **50 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_stream_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 7 tests | PASS | PASS |

Before: 7 passed / 2 failed. After: 8 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 5
deleted stream lines — `tools/stream.py:69, 106, 130, 177, 185` —
and nothing else. No new pair appears. `test_no_upward_imports`
still fails — the remaining 50 are class-(b) debt, reported
explicitly, not claimed passing.

### Neighbours (9 files, 222 tests → 223)

| | before | after |
|---|---|---|
| collected | 222 | 223 (+1 new test) |
| passed / failed / skipped | 217 / 4 / 1 | **219 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green`, `test_slots_quickstart.py::SlotsQuickstartDmTests::test_fresh_table_bets_and_spins_in_one_command` | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` — **identical stable names** |

The 4th before-failure is a pre-existing flake, not a slice
effect: `test_fresh_table_bets_and_spins_in_one_command` fails in
the combined before-run but **passes alone at base** (1 passed, run
explicitly before any edit), and passes in the combined after-run.
The three stable failures are identical before and after; the +2
passed is the new test plus the flake not reproducing. No new
failure was introduced.

### Own test files of the touched modules (5 files, junitxml)

`test_stream.py`, `test_cli_stream.py`, `test_stream_sweep.py`,
`test_anime_stream_standalone.py` (imports `run_stream`), and
`test_slice43_leftovers.py` (imports `_health`) — the stream-organ
suites plus the two files that import the tool module.

| | before | after |
|---|---|---|
| collected | 110 | 110 |
| passed / failed / skipped | **110 / 0 / 0** | **110 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 110/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.stream` 5, `nomorals.stream` 5,
`nomorals.stream._poll` 5, `nomorals.stream.dashboard_client` 5,
`nomorals.stream.phone_client` 5, `nomorals.os.timeline` 2,
`nomorals.cmdline.commands.stream` 7. `MODULE_PINS`: 131.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `run_stream(None, action="status")` → honest "down — no /health
  answer" + `page limit: 1000 events, drain depth: 50 pages` — the
  `:106` `_poll` leg still runs.
- `run_stream(None, action="dashboard")` → the rendered phone
  answer with per-job "Couldn't reach …" — the `:130` leg still
  runs (see the probe lesson above).
- `run_stream(None, action="events")` with no DB → "no timeline
  database on this context" — the `:98` timeline leg still runs.
- `run_stream(None, action="watch", n=1)` → "stream watch failed:
  URLError … Connection refused" — the `:177`/`:185` legs still
  run.
- `mint_stream_grant("secret", ttl_s=300)` works; the registry
  still loads `nomorals.tools.stream` by dotted name
  (`import_module(...).run_stream is run_stream`).
- Full probe script: `~/workspace/cap-sweep-scratch/s116/probes.py`
  (two probe corrections, not code issues — see above).

### Ruff on touched files

- Before (base blob of `test_layering.py`): 3 errors (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–113 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s116/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s116/tmp`.

- Exit code: **0**, single attempt, ~284 s (~4.7 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 90.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–115.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s116/doctor.log`.

## Leftovers

### Remaining violations: 50 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L4 → L5 bulk is 5/50 closed. The remaining 45
L4 → L5 lines, grouped for the next slices (from the table above):

| Next subgroup | Lines | Shape |
|---|---|---|
| `finance/standalone.py` | 5 | Mostly one organ (`finance.alerts`/`digest`/`commands` ×4) + `integrations.naija_shopping` ×1 — the largest remaining importer; needs the finance pin-split re-drawn or the shared pieces moved down (slice 109). |
| `tools/core_surfaces.py` | 4 | One organ (`context` + `context.sections`/`engine`) — pin-or-split candidate, same shape as this slice. |
| `tools/craft.py` | 4 | One organ (`craft` + `coverage`/`temporary`/`run`) — same shape. |
| `tools/sync.py` | 4 | One organ (`sync` + `sync.jobs`) — same shape. |
| `tools/federated_search.py` | 4 | Four organs (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) — less coherent; split by organ or take per-organ. |
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. (`tools/identity_standalone.py` is in the `agents.notifier` row above.) |

Recommended next: `finance/standalone.py` (5, largest remaining)
or any of the 4-line single-organ groups (`core_surfaces`,
`craft`, `sync`) — each is one importer, one organ, one decision,
the same shape as this slice.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 50 class-(b)
  violations are repaired.
- `test_slots_quickstart.py::SlotsQuickstartDmTests::test_fresh_table_bets_and_spins_in_one_command`
  is flaky in the combined run (fails in the before-run, passes
  alone at base and in the combined after-run) — pre-existing,
  unrelated to layering; needs a flake investigation of its own.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the stream pin — left for a census slice. (This slice's 1 new
  test widens the gap by 1, as slice 112's 1 new test did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; 1 stale comment
  corrected; new `test_tools_stream_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 130 → 131 (both mentions).
- `docs/CAPS_SWEEP_SLICE116.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s116/` —
  `upward_violations_before.txt` (55, base),
  `upward_violations_after.txt` (50), `l4l5_before.txt` (50),
  `layering_after.txt`, `neighbours_before.txt`,
  `neighbours_after.txt` / `neighbours_after.xml` (223: 219/3/1),
  `owntests_before.xml` / `owntests_after.xml` (110, 0 failures
  each), `owntests_before.txt` / `owntests_after.txt`,
  `diagnose.txt` / `pin_check.py` (static-importer scans + the
  target-module table), `simulate.py` / `simulate_out.txt`
  (pre-edit full-scan simulation: 55 → 50, exactly the 5 stream
  lines removed, 0 added), `dump_violations.py`, `probes.py` /
  `probes_out.txt`, `ruff_before.txt` / `ruff_after.txt`,
  `test_layering_base.py` (base blob for the ruff before-count),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `979b6e23` used for the fail-on-base
  check of the new test).
