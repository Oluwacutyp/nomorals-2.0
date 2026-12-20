# Caps sweep — slice 183: the slice-182 leftover — the planning defaults ignore `NM_HOME` and rewrite the real-home `world_graph.db`

## What this slice did

The slice-182 leftover, settled with evidence and fixed at the cause:
all four `nomorals/planning/` default DB paths ignored `NM_HOME`
entirely, so bare constructions read/wrote the real home's
`planning/*.db` even in an isolated home. The headline case,
`nomorals/planning/graph.py:97-98` `_default_db_path()` built from
`os.path.expanduser("~")`; the same defect class slices 160–167 and
179–181 closed in other organs, now in `planning/`. All four defaults
now resolve lazily through the existing seam
(`nomorals/core/paths.py` `nm_path`/`nm_home`) at construction/call
time; the unset default is byte-identical (`~/.nomorals`). Four pin
tests (one per organ) fail on pristine base and pass after.
Classification: **production defect (home-seam), fixed at the cause** —
not test isolation: the neighbour writer is production code
(`commitments/service.py:215 sync_graph` constructing a bare
`WorldGraph()`), and no test-side isolation could cover every bare
construction site (agents, CLI, scheduler, briefing all construct it
bare).

Worktree `~/workspace/nomorals-2.0-gc-s183`, base `136d2918`
(slice 182 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s183/tmp`. The real
`~/.nomorals` was snapshotted (whole tree, 8,158 files) before
every run; no real-home file was deleted. The base repro runs
deliberately rewrote the real-home planning DBs (that is the bug
being demonstrated); the rows they added are listed under
Leftovers, left in place.

## Diagnosis — the per-package path map

Grep of the whole `nomorals/planning/` package for hardcoded home
paths (`expanduser`, `Path.home`, `~/.nomorals`, `~/.devon`,
`NM_HOME`, `NOMORALS_HOME`): four defaults, one docstring, three
legitimate non-default uses. No `.devon` home anywhere in the
package; no module-level `_DEFAULT_DB`-style constant anywhere
(all four defaults are functions, evaluated at construction/call
time — nothing frozen at import, so no PEP 562 `__getattr__` and
no slice-169 guard update are needed).

| Site | Base behaviour | Disposition |
|---|---|---|
| `graph.py:97-98` `_default_db_path()` | `os.path.expanduser("~")` + `".nomorals"/"planning"/"world_graph.db"`; ignores `NM_HOME` **and** `NOMORALS_HOME` | **Fixed** → `str(nm_path("planning", "world_graph.db"))` |
| `route.py:346` `CostModel._default_path(profile)` | `os.path.expanduser("~/.nomorals/planning/cost_model.db")`; ignores `NM_HOME` and `NOMORALS_HOME`; termux branch (`":memory:"`) untouched | **Fixed** → `str(nm_path("planning", "cost_model.db"))`; `RoutePlanner` delegates via `self.cost._default_path(profile)`, so it is covered by the same change |
| `estimates.py:48` `_default_db()` | `os.environ.get("NOMORALS_HOME", expanduser("~/.nomorals"))`; honours legacy `NOMORALS_HOME`, ignores `NM_HOME` | **Fixed**, slice-162 shape: `os.environ.get("NOMORALS_HOME") or str(nm_home())` — legacy var still wins, seam covers the rest |
| `congestion.py:100` `_default_db()` | same shape as estimates | **Fixed**, same slice-162 shape |
| `service.py:98` `PlanningService` docstring | states the default as "``NOMORALS_HOME`` / ``~/.nomorals``" | **Updated** to the seam (`NM_HOME`; legacy `NOMORALS_HOME` still honoured by the estimates/congestion organs; `~/.nomorals` when unset) |
| `graph.py:105` `_is_termux()` | `"com.termux" in os.environ.get("HOME", "")` — termux detection, not a path | Legitimate, untouched |
| `route.py:343,591` | same termux detection (cost model + second planner class) | Legitimate, untouched |
| `service.py` (body) | `PlanningService` accessors construct the organs bare (`WorldGraph()`, `RoutePlanner()`, `EstimateStore()`, `ContentionMonitor()`) | Not a default itself — fixed by the four changes above |

Callers: every production `WorldGraph()` is bare (no explicit
path anywhere in `nomorals/`); `control_graph` constructs it bare;
`decisions/service.py:224,238`, `agents/goals.py:732`,
`agents/morning_briefing.py:1725`,
`agents/partner/runtime_memory.py:972`,
`cmdline/commands/decisions.py:67` all construct it bare. The
only explicit-path constructions are in tests (`":memory:"` or
`tmp_path`). No test pins a frozen planning default, and no test
uses a freeze-trap patch on a planning constant (the
`test_planning_p9.py:772,789` patches of
`nomorals.planning.graph._default_db_path` are `mock.patch`,
which restores cleanly — the function keeps its name and
signature).

### Probe table — where the DB lands (all with the `nomorals.__file__` guard)

Probe script `~/workspace/cap-sweep-scratch/s183/probes/probe.py`
(+ `probe_write.py`, which forces one write per organ). Case (a)
resolves the default strings only, never constructing, so it
never writes; (b)–(d) construct all four organs and add one row
each.

| Case | Base | After |
|---|---|---|
| (a) default env | all four → `~/.nomorals/planning/{world_graph,cost_model,estimates,congestion}.db` | identical — byte-identical unset default |
| (b) `NM_HOME` isolated | all four **still → real home**; construction + one write each proved it: `world_graph.db` sha `425c3483…` → `348da715…` (892,928 B), `congestion.db` `a584f179…` → `743d378d…`, `cost_model.db` `b59e03e7…` → `42b3713f…`, `estimates.db` `8f417a20…` → `4e58a465…`; nothing under the isolated `NM_HOME` | all four → `<NM_HOME>/planning/*.db`; all four DB files created there, writes land there; real-home planning shas unchanged |
| (c) sacrificial `HOME`, `NM_HOME` unset | all four → `<sacrificial-HOME>/.nomorals/planning/*.db` (expanduser follows `HOME`); real home untouched | identical — `nm_home()` falls back to `~/.nomorals`, which follows `HOME` |
| (d) post-import move of `HOME`+`NM_HOME` | defaults follow the moved `HOME` (`homeB/.nomorals/...`), **ignore** the moved `NM_HOME` (`nmB`) — the functions were already dynamic (call-time), the defect was *which* home they read, not frozen-ness | defaults follow the moved `NM_HOME` (`nmB/planning/*.db`); DBs land under `nmB` |
| (e) legacy `NOMORALS_HOME` only | estimates/congestion → `$NOMORALS_HOME/planning/*.db`; graph/route → `~/.nomorals/...` (never honoured it) | identical — the split is preserved deliberately |

### The neighbour reproduction — who writes `world_graph.db`, and how

Standard 9-file set under isolated `NM_HOME`, pristine base:
**248 / 0 / 1** (`test_9_boomplay_search_live` skipped), and the
**only** real-home change is `planning/world_graph.db`
897,024 → 905,216 B (sha `26da82cf…` → `956b7116…`). The three
failure journals land under the isolated `NM_HOME` (they already
honour the seam) — the graph DB is the sole leaker in the
isolated run. Plain base run: same 248 / 0 / 1, plus the three
journals and `world_graph.db` 892,928 → 897,024 B.

Per-file bisection (each file alone, isolated `NM_HOME`, sha
before/after): exactly two writers — `test_layering.py` and
`test_fix17_weaknesses.py`; the other seven never write. Traced
with a pytest plugin that logs bare-default constructions with
stacks (`s183_trace.py`): `test_layering.py`'s
`test_tools_commitments_standalone_composition_pin` (lines
4273–4277) drives `commitments/service.py:298 add` →
`:215 sync_graph` → `sync_ledger_to_graph(self._ledger,
WorldGraph())` — three bare constructions in that one test.
`test_fix17_weaknesses.py` writes only through
`test_16_layering_green`, which re-runs the whole
`test_layering.py` in a subprocess (hence zero in-process
captures). One production call site, two test files funnel
through it.

## What changed

| File | Change |
|---|---|
| `nomorals/planning/graph.py` | `_default_db_path()` → `str(nm_path("planning", "world_graph.db"))` + docstring stating the old defect and the seam contract; `from ..core.paths import nm_path`. (+15 / −2) |
| `nomorals/planning/route.py` | `CostModel._default_path()` → `str(nm_path("planning", "cost_model.db"))` (termux `":memory:"` branch untouched); same import. (+8 / −1) |
| `nomorals/planning/estimates.py` | `_default_db()` → slice-162 shape (`NOMORALS_HOME or nm_home()`); `from ..core.paths import nm_home`. (+7 / −1) |
| `nomorals/planning/congestion.py` | `_default_db()` → same slice-162 shape. (+7 / −1) |
| `nomorals/planning/service.py` | `PlanningService` docstring updated to the seam. (+4 / −1) |
| `tests/test_world_graph.py`, `tests/test_route.py`, `tests/test_estimates.py`, `tests/test_congestion.py` | One pin test each (slice-165 shape): default under the right home, post-import move followed, explicit path wins, unset default unchanged; estimates/congestion also pin legacy `NOMORALS_HOME` still winning; graph pins `NOMORALS_HOME` *not* honoured (it never was — the seam is the contract). (+49 / +41 / +47 / +47) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,257 → **53,261** (+4 pins), total lines 2,261,574 → **2,261,723** (+149), test files 2,556, total files 5,863, `nomorals/` lines 1,471,852 → **1,471,867** (+15); date/branch → 2026-12-19 `feat/games-classes-improve-slice183`. |
| `docs/CAPS_SWEEP_SLICE183.md` | This doc. |

No module constant was added (none existed), so no PEP 562
`__getattr__` and no `LAZY_CONSTANTS` guard update. No assertion
weakened, no test skipped or deleted, and nothing outside the
`planning/` home-path defaults was touched (clock ratchet pin,
layering file, `test_dynamic_imports_are_frozen`, census other
than the documented regen, slice-169 guard logic, slices 170–182
fixes all untouched). No `.py` file was added or removed between
regen and commit.

## Before / after

### The pin tests

| | before (pristine base) | after |
|---|---|---|
| 4 pins (`test_default_db_path_honours_nm_home`, `test_cost_model_default_path_honours_nm_home`, `test_default_db_honours_nm_home` ×2) | **All 4 FAIL** — proven on a base extraction (`git archive 136d2918`, `s183/base/`), pins appended to the base test files (`pins_base.xml`, 4 failed) | **4 / 0 / 0** (`pins_after.xml`); re-run with a real-home snapshot before/after: real home byte-identical (`pins_after2`) |

### The planning organ — 12 files

| | before (pristine base) | after |
|---|---|---|
| `test_world_graph.py`, `test_congestion.py`, `test_estimates.py`, `test_route.py`, `test_planning_sweep.py`, `test_planning_*_failures.py` (×5), `test_planning_focus_standalone.py`, `test_planning_p9.py` | **398 tests, 397 passed / 1 failed / 0 skipped** (`organ_before.xml`) | **402 tests, 401 passed / 1 failed / 0 skipped** (`organ_after.xml`, +4 pins) |
| the 1 failure, both runs | `test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged` — asserts `household_available() is False`, gets `True`; fails alone at base too (`household_alone_base.xml`). Pre-existing, environment-dependent (the household layer is present in this cell's checkout, so the "not merged" assumption fails) — unrelated to planning defaults, untouched | identical failure, same test, same assertion |

### The slice-169 guard test

| | before | after |
|---|---|---|
| `tests/test_lazy_constants_guard.py` | **4 / 4** (`guard_before.xml`) | **4 / 4** (`guard_after.xml`) — no update needed: no lazy constant was added, and no `__getattr__` site was introduced |

### Neighbours — standard 9-file set (249 tests)

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neighbours_plain_before.xml`); real-home writes: 3 failure journals + `world_graph.db` 892,928 → 897,024 B | **248 / 0 / 1** (`neighbours_plain_after.xml`); same shape — journals + `world_graph.db` 913,408 → 921,600 B (correct: no `NM_HOME` means the real home *is* the default) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** (`neighbours_iso_before.xml`); **only** real-home change: `world_graph.db` 897,024 → 905,216 B — the leak | **248 / 0 / 1** (`neighbours_iso_after.xml`); **real home byte-identical** (empty diff over the whole 8,157-file tree); `world_graph.db` (32,768 B) lands under the isolated `NM_HOME/planning/` |
| skip (all four runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

### Ruff on the touched files

Base counts via `git show 136d2918:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/planning/graph.py` | 3 (F401 `asdict`, F401 `Optional`, I001) | 3 — identical |
| `nomorals/planning/route.py` | 12 | 12 — identical |
| `nomorals/planning/estimates.py` | 2 (F401 `json`, B905) | 2 — identical |
| `nomorals/planning/congestion.py` | 2 (I001, UP035) | **1** (UP035) — the I001 is resolved as a side effect of the fix itself: the added `from ..core.paths import nm_home` sits in the first-party block with the blank-line separation the unsorted block was missing. The UP035 (`Callable`/`Iterator` from `typing`) is pre-existing and untouched, out of scope |
| `nomorals/planning/service.py` | 0 | 0 |
| `tests/test_world_graph.py` | 1 (F401 `pytest`) | 1 — identical |
| `tests/test_congestion.py` | 1 (F401 `pytest`) | 1 — identical |
| `tests/test_estimates.py` | 1 (F401 `pytest`) | 1 — identical |
| `tests/test_route.py` | 3 | 3 — identical |

All remaining findings are pre-existing and untouched, out of scope.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `logs/regen.txt`): test
functions 53,257 → **53,261** (+4 pins), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,574 → **2,261,723** (+149 counted),
`nomorals/` lines 1,471,852 → **1,471,867** (+15). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice183`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (run together with the slice-169 guard test,
4/4 — 11/11 in `stale_guard_after.xml`). No stale figure remains
in either doc (grep for `53,257`, `2,261,574`, `1,471,852`,
`slice182` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s183/tmp`.

- Single attempt (`logs/doctor.log`): exit code **0**, captured
  directly, 09:32:46 → 09:36:57 UTC (251 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–182. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s183/logs/doctor.log`.

## Leftovers

- **Base-repro rows left in the real-home planning DBs.** The
  base probes deliberately wrote into the real home (that is the
  bug being demonstrated); the rows are identifiable and were
  left in place — no real-home file was deleted, and rows were
  not surgically removed either. In `planning/world_graph.db`: a
  `schedule` node labelled "probe flight" (probe case b). In
  `planning/congestion.db`: resource `s183-probe-key` + one hold
  by agent `s183-agent`. In `planning/cost_model.db`: one route
  actual `s183a` → `s183b`, 42.0 min. In
  `planning/estimates.db`: one actual for task type
  `s183-probe-task` (predicted 10.0, actual 12.0). The neighbour
  base runs also appended ordinary graph rows (commitments sync
  projections) to `world_graph.db` — it grew 892,928 → 913,408 B
  across the base repro runs, and the after-fix plain run (correct
  behaviour, no `NM_HOME`) took it to 921,600 B. A later
  cleanup can drop the `s183-*` / "probe flight" rows; the parent
  decides.
- **The three failure journals are still rewritten by the plain
  neighbour run** (`failures/agency.json`,
  `failures/media-download-failures.json`,
  `failures/tools.registry.json` — plain before: 5,721 → 5,879 B
  etc.). They already honour the seam (they land under an
  isolated `NM_HOME`), so the plain-run rewrite is correct
  behaviour, not a leak — but it is real-home churn on every
  plain run, carried from slices 181–182.
- **The organ run deletes `failures/planning.json` from the real
  home** (whole-tree diff after the base organ run: `DELETED
  failures/planning.json` — the failure-ledger tests'
  `clear_failures()` running against the ambient home). Test-side
  isolation gap, out of scope for this slice (the slice is the
  production defaults, not the failure ledger).
- `test_commitments_household_honest_when_unmerged` fails at
  base in this cell (household layer present; see the organ
  table) — pre-existing, unrelated, untouched.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base
  in this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–182's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched; this slice is only the
  four planning defaults plus their pins.
