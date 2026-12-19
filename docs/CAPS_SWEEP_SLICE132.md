# Caps sweep — slice 132: the tools/commitments_standalone singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–131
worked them down to **12**, all class (b). This slice resolves the
`tools/commitments_standalone.py` subgroup — its single line, against
the target `nomorals.tools.scheduling` — by pinning the importer at
L5 as a genuine composition surface, in the T1.6 shape (slices
116–129, 131). The violation count drops 12 → **11**. Unlike slice
130's packs line, this importer has no L4 static importer, so the
pin rule holds cleanly here — the slice-130 warning was checked
first and does not bite. No other debt group was touched (not the
other 6 L4 → L5 singletons, nor the 5 `cognition/surfaces.py`
L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

**Recovery completion.** The first attempt at this slice
implemented the fix and ran most of the verification, then was
killed by a runtime restart drain (infra kill, same as slice 115's
first attempt) BEFORE doctor, the slice doc, and the commit. That
agent is not resumable. This slice is finished by a fresh agent on
the same branch/worktree/base: the first attempt's uncommitted
changes were verified claim-by-claim (see Method, step 1), every
baseline artifact was re-run rather than trusted, doctor was run,
this doc was written, and the commit was made. Nothing was taken
on trust from the killed attempt.

Worktree `~/workspace/nomorals-2.0-gc-s132`, base `c988bf24` (slice
131 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s132/tmp`.

## Method

1. Verified the worktree state left by the first attempt before
   touching anything: `git log` head still `c988bf24`, `git status`
   exactly two files modified (`tests/test_layering.py` +186/-2,
   `ARCHITECTURE.md` 147 → 148), no production file touched. Read
   the first attempt's scratch scripts (`diagnose.py`,
   `simulate_all.py`, `dump_violations.py`) and outputs before
   reusing them.
2. Re-verified the baseline artifacts rather than trusting them:
   re-ran `dump_violations.py` against the current tree — the
   after-list matches the saved `upward_violations_after.txt`
   exactly (11 lines, byte-identical diff); re-ran the pin check
   in memory (`reverify_pin.py`): with the pin removed the scan
   returns 12 with exactly the commitments_standalone line back,
   with it applied 11, 0 added; re-ran simulation scenarios B
   (scheduling → L4: 13, +2) and C (extended chain: 29, +18) —
   all match the first attempt's numbers.
3. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
4. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L3
   commitments service plus an L5 scheduling leg, with no static
   importer below L5 — the T1.6 pin. The target-down chain was
   simulated the same way and rejected on mechanics.
5. Implemented the pin (first attempt), then proved behaviour
   unchanged with before/after runs of the neighbour set and the
   touched module's own test files — re-run fresh by this agent
   (`neighbours_reverify`, `owntests_reverify`), not just read
   from the killed attempt's logs.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/commitments_standalone.py:46` | `nomorals.tools.scheduling` | the scheduling tool's resolver (`_scheduler`) |

The import is at module top level (`:46`), so it is a real
violation under the test's scan, not a lazy-import artifact.

## Decision, with evidence

### The line (`:46`, the commitments brain tool) — PIN THE IMPORTER L5

The `commitments` tool is the commitments brain tool — "the
obligation layer for Devon herself" (its own docstring) — over the
L3 commitments service (status/list/add/kept/broken/cancel/
overdue/due/reliability/verify/household/extract/audit), plus the
remind action, whose arm leg composes the L5 scheduling surface:
it arms one-shot message jobs on the canonical agent scheduler
through the scheduling tool's own resolver (`_scheduler`,
tools/scheduling.py:24 — extras → facade → registry cache →
construct). The reuse is by explicit design ("Same resolution as
the scheduling tool", commitments_standalone.py:37) so arming
behaves identically to the scheduling tool itself. That is what
the tool IS, not a mechanical reach.

| Fact | Evidence |
|---|---|
| Role | A brain tool surface over the L3 commitments service plus an L5 scheduling leg. Same shape as `tools/ta` (slice 124, a tool surface over an L3 organ plus L5 legs, pinned L5) and `tools/identity_standalone` (slice 123, a single L5 tick leg pins the surface): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | `commitments.service` `:20` (L3) + `core.policy` `:24` (L1) + `tools.scheduling` `:46` (L5) + `commitments.ledger` `:195` (L2). Nothing else. |
| Static importers (`min_importer` 7) | Exactly one: `cmdline/commands/commitments` (L7, `:52`, the `nm commitments` CLI, lazy inside `_cmd_commitments`). The tools registry loads it dynamically by dotted name (`registry.py:3592 "commitments_standalone"`). So 5 <= 5 <= 7 satisfies the pin rule. |
| Pin rule | 5 <= 5 <= 7 ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `tools/scheduling`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, scheduling has no static importer below L5. |

### The target — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `tools/scheduling` (L5, pinned) | 5 (`agents.scheduler` `:36`, `core.policy` `:75`, `triggers.engine` `:347`) | 4 — this module, `:46` (the only one) | **Stays L5: pinning it down FAILS MECHANICALLY** (12 → 13 at L4, +2, scenario B — it strands its `agents.scheduler` `:36` and `triggers.engine` `:347` legs; the extended chain adds 18, 12 → 29, scenario C). It is the scheduling tool itself: the surface that resolves the canonical agent scheduler. Re-layering it as L4 foundation would mis-state the tool that owns scheduler resolution. |
| `commitments/service` (L3) | 3 (`core.limits`, `commitments.ledger`, `household.service`, `planning.commitment_sync`, `planning.graph`) | 4 (`agents/partner/runtime_reach` L5, `cmdline/commands/commitments` L7, this module L4) | Stays L3; the commitments service the tool composes. Nothing to fix here — the tool imports it downward already. |
| `commitments` (package, L2) | 2 (ledger, service) | none | Stays L2. |
| `cmdline/commands/commitments` (L7) | 7 (service, this tool, `cmdline/commands/schedule`) | 7 (`cmdline/dispatch`) | Stays L7; the CLI that consumes the tool. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted), and scenarios A/B/C were re-run fresh by this agent
(`reverify_pin.py`) with identical results. Unlike slices 116–131,
this slice is bounded by MECHANICS, not just role: the chain-down
scenarios fail on the numbers as well as on role.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/commitments_standalone`) | 12 → **11**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer below L5, and the pin also repairs scheduling's own pin rule. |
| B. Chain: the scheduling tool → L4 (`MODULE_PINS` entry) | 12 → **13**: 1 removed, **2 added** — FAILS MECHANICALLY (the `triggers.engine` `:347` and `agents.scheduler` `:36` legs arrive), and role-wrong (the scheduling tool is the scheduler-resolution surface, not L4 foundation). |
| C. Chain: scheduling tool → L4 + `agents.scheduler` → L4 + `triggers.engine` → L4 | 12 → **29**: 1 removed, **18 added** — FAILS MECHANICALLY, badly (scheduler and engine legs cascade into autonomy_ledger, failures, notifier, job_reports, brain_dispatch, triggers.store/actions/config/failures/models/templates/sources). |
| D. Chain: importer → L5 + scheduling tool → L4 | 12 → **13**: 1 removed, **2 added** — FAILS MECHANICALLY (same as B; the scheduling leg of the pair is the same mis-statement). Redundant with A anyway. |

- **Move the consumed piece down.** Rejected: the consumed leg is
  the scheduling tool's own resolver — the canonical scheduler
  resolution — not a small data/helper leaf like slice 130's
  tutorial chain. Moving it down would mean moving the scheduling
  tool, which is scenario B under another name.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  the remind arm leg must resolve the same scheduler the
  scheduling tool resolves; re-pointing at `agents.scheduler`
  directly would still be L5 (the scheduler is itself L5) and
  would break the "same resolution as the scheduling tool"
  contract.
- **Inject the scheduler via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `commitments ... remind --arm` works for every registry
  caller, and the arm path already resolves the scheduler through
  the registry context when present (see the new test) and fails
  honestly when no scheduler exists anywhere.
- **Pin `tools/commitments_standalone` below L5.** Fails on its own
  imports (`max_imported` 5 via the `:46` leg — L5 is the only pin
  that covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 11 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.commitments_standalone` → 5, after `nomorals.tools.codews`); new `test_tools_commitments_standalone_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 147 → 148 (both mentions). |
| `docs/CAPS_SWEEP_SLICE132.md` | This doc. |

`MODULE_PINS` goes 147 → 148 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test.

### The new test

`TestLayering.test_tools_commitments_standalone_composition_pin`
asserts the pin contract: the pin values
(`tools/commitments_standalone` 5, `tools` still 4,
`tools/scheduling` still 5, `commitments.service` 3,
`commitments` 2), the module still statically imports the
scheduling tool and the commitments service (the pin re-layers
the composer, it does not remove the composition), the `:46` leg
still runs — remind with arm arms through the registry-cache leg
(the same drive as `tests/test_games_slice5.py`'s
`test_tool_remind_lists_and_arms_with_dedupe`, with the scheduler
on the registry context instead of in params: 3 commitments, 2
armed, dedupe on the second call, 2 scheduler jobs) — and arming
with no scheduler anywhere still fails honestly ("no scheduler"),
and the tool's only production static importer is the L7
`nm commitments` CLI (computed with the test's own scan
functions over `iter_modules`, not assumed), while the registry
still loads it dynamically by dotted name
(`registry.py:3592 "commitments_standalone"`, with the census
comment).

- **Fail-on-base verified**: the new test was run by the first
  attempt in a pristine base worktree at `c988bf24`
  (`~/workspace/cap-sweep-scratch/s132/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`).

## Before / after

### `tests/test_layering.py` (26 tests → 27 tests)

| test | before (base `c988bf24`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 12 violations | FAIL — **11 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_commitments_standalone_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 24 tests | PASS | PASS |

Before: 24 passed / 2 failed. After: 25 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted commitments_standalone line —
`tools/commitments_standalone.py:46 (L4) imports nomorals.tools.scheduling (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 11 are
class-(b) debt, reported explicitly, not claimed passing. This
agent re-ran the layering suite fresh (`layering_reverify.txt`,
27 tests, same 2 failures); the only diff vs the first attempt's
`layering_after.txt` is the ordering of two set-element lines in
the `test_dynamic_imports_are_frozen` message (same 6 imports)
and the junitxml filename.

### Neighbours (9 files, 239 tests → 240)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 239 | 240 (+1 new test) |
| passed / failed / skipped | 235 / 3 / 1 | **236 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 passed is the new test. This agent re-ran the neighbour
set fresh (`neighbours_reverify.txt` / `.xml`, 240 tests,
236/3/1) and it matches the first attempt's `neighbours_after`
exactly — same counts, same failure names, same skip. No new
failure was introduced.

### Own test files of the touched module (2 files)

`test_games_slice5.py` (commitments remind tool) and
`test_planning_focus_standalone.py` (commitments service).

| | before | after |
|---|---|---|
| collected | 71 | 71 |
| passed / failed / skipped | **70 / 1 / 0** | **70 / 1 / 0 — identical** |
| failure | `test_commitments_household_honest_when_unmerged` | **identical name** |

The pin changes no behaviour — the same tool, the same service —
and the identical 70/1/0 confirms it. The one failure is
pre-existing: on main the #15 household layer is not merged, so
the unified view reports household as available when the test
expects it unavailable; the first attempt ran it alone at base
(`owntest_flake_alone.xml`) and it fails there too, so it is not
order-dependent and not caused by this slice. This agent re-ran
the own-test files fresh (`owntests_reverify.txt` / `.xml`, 71
tests, 70/1/0) with the identical single failure.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.commitments_standalone` 5, `nomorals.tools` 4,
`nomorals.tools.scheduling` 5, `nomorals.commitments.service` 3,
`nomorals.commitments` 2.
`MODULE_PINS`: 148. Violations: 11.
Full probe: `~/workspace/cap-sweep-scratch/s132/diagnose.txt`
(first attempt) and `~/workspace/cap-sweep-scratch/s132/reverify_pin.py`
(this agent's fresh re-verification).

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–131
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +38 from the pin comment, SIM102 +186 from the
  new test), `ruff_after.txt`. No new error was introduced; the
  pre-existing ones are left alone (out of scope for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s132/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s132/tmp`. Run by this
agent — the first attempt was killed before doctor.

- Exit code: **0**, single attempt, ~293 s (~4.9 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 85.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–131.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s132/doctor.log`.

## Leftovers

### Remaining violations: 11 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/commitments_standalone` subgroup is 1/1
closed. The remaining 6 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 131's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 6 singletons | 1 each | `tools/health_standalone.py`, `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 6 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice's chain was bounded by MECHANICS as well as role
(scenarios B/C/D all fail on the numbers: 12 → 13 / 29 / 13) —
unlike slices 116–131, where the chain was mechanically clean
and only role-rejected. The slice-130 warning still stands as
the first check: a module with an L4 static importer cannot be
pinned up.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 11 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the commitments_standalone pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)
- `test_commitments_household_honest_when_unmerged`
  (`test_planning_focus_standalone.py`) fails at base too (the #15
  household layer is not merged on main) — pre-existing, not caused
  by this slice.

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_commitments_standalone_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 147 → 148 (both mentions).
- `docs/CAPS_SWEEP_SLICE132.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s132/` —
  `upward_violations_before.txt` (12, base),
  `upward_violations_after.txt` (11),
  `dump_violations_reverify.txt` (re-run after-list, identical),
  `reverify_pin.py` (fresh pin-revert + B/C re-verification),
  `neighbours_before.txt` / `neighbours_before.xml` (239: 235/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (240: 236/3/1),
  `neighbours_reverify.txt` / `neighbours_reverify.xml` (240: 236/3/1, fresh re-run),
  `owntests_before.txt` / `owntests_before.xml` (71, 70/1/0),
  `owntests_after.txt` / `owntests_after.xml` (71, 70/1/0),
  `owntests_reverify.txt` / `owntests_reverify.xml` (71, 70/1/0, fresh re-run),
  `owntest_flake_alone.xml` (the 1 own-test failure, alone at base),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin commitments_standalone 12 -> 11, 0 added, accepted; B scheduling -> L4 12 -> 13, +2, mechanically rejected; C extended chain 12 -> 29, +18, mechanically rejected; D both 12 -> 13, +2, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (26 tests: 24/2),
  `layering_after.txt` / `layering_after.xml` (27 tests: 25/2),
  `layering_reverify.txt` / `layering_reverify.xml` (27 tests: 25/2, fresh re-run),
  `doctor.log` (exit 0, single attempt, ~293 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `c988bf24`
  used for the fail-on-base check of the new test).
