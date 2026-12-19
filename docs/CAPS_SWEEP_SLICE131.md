# Caps sweep — slice 131: the tools/codews singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–130
worked them down to **13**, all class (b). This slice resolves the
`tools/codews.py` subgroup — its single line, against the target
`nomorals.codews` — by pinning the importer at L5 as a genuine
composition surface, in the T1.6 shape (slices 116–129). The violation
count drops 13 → **12**. Unlike slice 130's packs line, this
importer has NO L4 static importer, so the pin rule holds cleanly
here — the slice-130 warning was checked first and does not bite.
No other debt group was touched (not the other 7 L4 → L5 lines, nor
the 5 `cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s131`, base `2ec647bc` (slice
130 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s131/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s131/upward_violations_before.txt`):
   **13 unique lines**. The 1 codews line is at
   `tools/codews.py:32` — the same violation slice 109/116 listed,
   line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5 organ,
   with no static importer below L5 — the T1.6 pin. The target-down
   chain was simulated the same way and rejected on role.
4. Simulated all four candidate fixes against the FULL violation
   list before editing (`simulate_all.py`,
   `simulate_all_out.txt` — one script, four scenarios, each
   applied in memory on `MODULE_PINS`/`LAYERS` and reverted).
5. Implemented the pin, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched module's own test file.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/codews.py:32` | `nomorals.codews` | `CodeWorkspace`, `apply_patch`, `review_patch`, `run_build`, `run_tests` |

The import is lazy — inside `register`, the function that attaches
the `code_workspace` tool to a registry — and the test's scan counts
lazy imports (ast.walk), so it is a real violation, not a
top-level-only artifact.

## Decision, with evidence

### The line (`:32`, the code-workspace tool) — PIN THE IMPORTER L5

The `code_workspace` tool is the CodeWorkspace for Devon herself:
status/branches/diff/log/commit compose `CodeWorkspace`, the repo
object (`codews/workspace.py:46`); patch_review/patch_apply compose
`review_patch`/`apply_patch` (`codews/patch.py:292/:506`); test/build
compose `run_tests`/`run_build` (`codews/run.py:326/:444`) — all
five names defined only in the L5 codews organ, with no
lower-layer home. Every one of its ten actions is a composition
call over that organ, mirroring `nm repo` verb for verb (its own
docstring). That is what the tool IS, not a mechanical reach.

### The importer — `tools/codews` pins L5

| Fact | Evidence |
|---|---|
| Role | A brain tool surface over the L5 codews organ (see above). Same shape as `tools/mesh` (slice 128) and `tools/hub_server` (slice 129) — and the three sibling surfaces over this same organ are already pinned L5: `tools/compute`, `tools/explain_command`, `tools/datatools` ("tool *surface* over the L5 codews organ"). This pin makes the organ's four tool surfaces consistent. |
| Own imports (`max_imported` 5) | `core.policy` `:21` (L1) + `codews` `:32` (L5). Nothing else. |
| Static importers (`min_importer` — none) | NONE. The tools registry loads it dynamically by dotted name (`registry.py:3630 "codews"`), and the `nm repo` CLI imports the codews organ directly, never the tool. So 5 <= 5 <= (no importer). |
| Pin rule | 5 <= 5 <= (no importer) ✓ — the T1.6 shape. |

### The target organ — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `codews` (package `__init__`) | 5 (its 8 submodules: compute, explain, man_corpus, patch, run, textfmt, wolfram, workspace) | none (the package import is attributed here, never to `__init__` itself) | **Stays L5: pinning it down is mechanically clean (13 -> 12, 0 added, scenarios B/C/D) but REJECTED ON ROLE** — it is a declared L5 organ (LAYERS: "codews/ is the Wave K code workspace object (repo/branch/worktree/patch/test/build): an L5 organ beside agents/missions, reusing core/diff and tools/git"), the repo-mutation engine (patch apply, commit, test runs, builds); re-layering it as L4 foundation would let any L4 module import the engine that mutates checkouts (slices 120/122/127/128: mechanically clean yet role-rejected). Note the package pin (scenario C) matches its submodules by longest prefix, so C re-layers the whole organ too — it is not a narrower fix than B. |
| `codews/workspace` | 1 (`core.events`, `core.logging_setup`) | 5 (`codews/patch`, `codews/run`) | Stays L5; the workspace leaf is core-only, but it is the organ's repo object, imported by the organ's own patch/run engines — pinning it down alone would not fix the `:32` leg anyway (the tool imports the package, not the leaf). |
| `codews/patch` / `codews/run` | 5 (workspace + core/storage) | 5 (`agents/repair_pipeline`) | Stay L5; the patch/test/build engines the tool composes. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). This slice is bounded by ROLE, not mechanics: every
scenario is mechanically clean (13 -> 12, 0 added), so the
decision is the role argument above, not a simulation edge.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/codews`) | 13 → **12**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer below L5, and its three sibling surfaces over the same organ are already pinned L5. |
| B. Chain: the codews organ → L4 (`LAYERS` entry) | 13 → **12**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (see the target table above): the declared L5 repo-mutation organ is not L4 foundation. |
| C. Chain: the codews package pin → L4 (`MODULE_PINS` entry) | 13 → **12**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE for the same reason; the pin matches submodules by longest prefix, so it re-layers the whole organ, not just the package surface. |
| D. Chain: importer → L5 + organ → L4 | 13 → **12**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (same as B; the organ leg of the pair is the same mis-statement). |

- **Move the consumed piece down.** Rejected: the consumed names
  ARE the organ's core API (the repo object + the patch engine +
  the test/build runner), not a small data/helper leaf like slice
  130's tutorial chain. Moving them down would mean moving the
  whole organ, which is scenario B under another name.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  each consumed name is defined only in its L5 codews module
  (workspace.py:46, patch.py:292/506, run.py:326/444). Re-pointing
  at the submodules (`codews.workspace`, `codews.patch`,
  `codews.run`) would still be L5 — the same violation, split
  three ways.
- **Inject the organ via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `code_workspace` works for every registry caller (the
  registry loads it by dotted name with no per-caller wiring),
  and an injected organ would still be the L5 organ — the import
  would move, not disappear.
- **Pin `tools/codews` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:32` leg — L5 is the only pin that
  covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 12 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.codews` → 5, after `games/tutorial_steps`); new `test_tools_codews_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 146 → 147 (both mentions). |
| `docs/CAPS_SWEEP_SLICE131.md` | This doc. |

`MODULE_PINS` goes 146 → 147 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test.

### The new test

`TestLayering.test_tools_codews_composition_pin`
asserts the pin contract: the pin values
(`tools/codews` 5, `tools` still 4, `codews` still 5,
`codews/workspace`, `codews/patch`, `codews/run` still 5), the
module still statically imports the codews package (the pin
re-layers the composer, it does not remove the composition),
the `:32` leg still runs — status / branches / patch_review /
patch_apply through the organ against a scratch git repo (the
same drive as `tests/test_craft_webgames_standalone.py`'s
`test_code_workspace_tool`, plus an unknown-action error) — and
no production module statically imports the tool at all
(computed with the test's own scan functions over
`iter_modules`, not assumed: empty importer list), while the
registry still loads it dynamically by dotted name
(`registry.py:3630 "codews"`).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `2ec647bc`
  (`~/workspace/cap-sweep-scratch/s131/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).

## Before / after

### `tests/test_layering.py` (25 tests → 26 tests)

| test | before (base `2ec647bc`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 13 violations | FAIL — **12 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_codews_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 23 tests | PASS | PASS |

Before: 23 passed / 2 failed. After: 24 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted codews line —
`tools/codews.py:32`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 12 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 238 tests → 239)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 238 | 239 (+1 new test) |
| passed / failed / skipped | 234 / 3 / 1 | **235 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | **identical name** (live error wording differs: http_403 — same skip, the live site's reply changed between runs) |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test file of the touched module (1 file)

`test_craft_webgames_standalone.py` (codews tool).

| | before | after |
|---|---|---|
| collected | 26 | 26 |
| passed / failed / skipped | **26 / 0 / 0** | **26 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same organ —
and the identical 26/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.codews` 5, `nomorals.tools` 4, `nomorals.codews` 5,
`nomorals.codews.workspace` 5, `nomorals.codews.patch` 5,
`nomorals.codews.run` 5.
`MODULE_PINS`: 147. Violations: 12.
Full probe: `~/workspace/cap-sweep-scratch/s131/probes_after.txt`.

### Ruff on touched files

- Before (base): **4 errors** — `test_layering.py` 3 (the
  same pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–130
  recorded), `tools/codews.py` 1 pre-existing `F841`
  (`context = registry.context` assigned but never used, `:40` —
  left alone: out of scope for this slice).
- After: **4 errors, identical codes** — `test_layering.py` 3
  (shifted line numbers only: SIM108s +32, SIM102 +149, from the
  pin comment + new test), `tools/codews.py` 1 (`F841`, same
  line).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s131/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s131/tmp`.

- Exit code: **0**, single attempt, ~233 s (~3.9 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 86.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–130.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s131/doctor.log`.

## Leftovers

### Remaining violations: 12 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/codews` subgroup is 1/1
closed. The remaining 7 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 130's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 7 singletons | 1 each | `tools/commitments_standalone.py` (`tools.scheduling`), `tools/health_standalone.py`, `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 7 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice's chain was bounded by ROLE, not mechanics (every
scenario was mechanically clean, 13 -> 12, 0 added) — the
importer pin won because the tool genuinely composes the organ
and has no static importer below L5, and because its three
sibling surfaces over the same organ are already pinned L5. The
slice-130 warning still stands as the first check: a module
with an L4 static importer cannot be pinned up.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 12 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the codews pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_codews_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 146 → 147 (both mentions).
- `docs/CAPS_SWEEP_SLICE131.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s131/` —
  `upward_violations_before.txt` (13, base),
  `upward_violations_after.txt` (12),
  `neighbours_before.txt` / `neighbours_before.xml` (238: 234/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (239: 235/3/1),
  `owntests_before.txt` / `owntests_before.xml` (26, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (26, identical 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin codews 13 -> 12, 0 added, accepted; B organ
  -> L4 13 -> 12, 0 added, role-rejected; C package pin -> L4
  13 -> 12, 0 added, role-rejected; D both 13 -> 12, 0 added,
  role-rejected),
  `dump_violations.py`, `probes_after.py` / `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (25 tests: 23/2),
  `layering_after.txt` / `layering_after.xml` (26 tests: 24/2),
  `doctor.log` (exit 0, single attempt, ~233 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `2ec647bc`
  used for the fail-on-base check of the new test).
