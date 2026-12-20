# Caps sweep — slice 185: the slice-184 leftover — isolate `tests/test_world_graph.py`

## What this slice did

The slice-184 leftover, settled with evidence and fixed at the cause:
the plain planning-organ run still appended 3
`graph.sync_from_memory.import` entries to the real home's
`failures/planning.json`. The bisection below proves the full writer
set in `tests/test_world_graph.py` is exactly three tests — not just
the one slice 184 named — each reaching the journal through the same
mechanism: `sync_from_memory()` with no manager tries the default
`MemoryManager`, whose `__init__` fails
(`missing 1 required positional argument: 'context'`), and
`graph.py:1101` records the failure. The journal already honours the
seam (`nomorals/core/failure_store.py` `home_dir()`: `NM_HOME` first,
else `~/.nomorals`, resolved fresh on every operation) — proven by
probe for each writer, so no production code was touched. The fix is
test-side only: the three proven writers take `(tmp_path,
monkeypatch)` and point `NM_HOME` at a tmp home (the slice-175/182/184
shape, already used by this file's slice-183
`test_default_db_path_honours_nm_home`), and one guard test pins the
real-home journal byte-identical-or-absent across a subprocess run of
the three writers with `NM_HOME` unset.
Classification: **test-isolation defect, fixed at the cause** — not a
production defect: every write follows `NM_HOME` when set, and the
plain-run appends are correct-behaviour churn (the real home *is* the
default when `NM_HOME` is unset), just churn this slice removes from
the file's tests.

Worktree `~/workspace/nomorals-2.0-gc-s185`, base `f2d5dc89`
(slice 184 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s185/tmp`. The real
`~/.nomorals` was snapshotted (whole tree) before every run. The
real-home `failures/planning.json` was ABSENT when this slice started
(tree 8,157 files); the slice's own before-probes created it (12
entries, all `graph.sync_from_memory.import`, preserved in
`s185/journal_before_cleanup_12entries.json`), and it was removed at
the end of the before-phase, restoring the pre-slice state
(`planning.json` ABSENT, tree 8,157 files) — every after-run below
therefore starts from ABSENT and must leave it ABSENT. No other
real-home file was deleted by the slice. (One anomaly, recorded not
explained away: the very first `find | wc -l` said 8,154 files while
the first `snap.py` snapshot, seconds later, said 8,157 — matching
slice 184's end state; the bisect-start → first-test diff shows 0
paths changed, so the delta predates this slice's runs and is most
likely another slice's concurrent work on the shared home.)

## Diagnosis — the bisection, and the mechanism per writer

### The mechanism (production code, untouched)

`nomorals/planning/graph.py::sync_from_memory` (line 1086): with
`memory=None` it tries `from ..memory.manager import MemoryManager;
mgr = MemoryManager()`; the constructor requires a `context`
argument, so it raises `TypeError`, caught at line 1100–1102, which
calls `record_failure("graph.sync_from_memory.import", exc)` and
returns 0. `record_failure` (`nomorals/planning/failures.py`) writes
through the module-level `_store = _failure_store.Store('planning')`
to `failures/planning.json` under `home_dir()` —
`nomorals/core/failure_store.py:106-109`: `raw =
os.environ.get("NM_HOME") or "~/.nomorals"`, resolved fresh on every
operation. The three writers reach that call three different ways:

| Writer | Path to `record_failure` |
|---|---|
| `test_sync_from_memory_never_raises` | calls `g.sync_from_memory(None)` directly (the `object()` call first returns 0 without recording — no `recall` method) |
| `test_chat_breaks_path_clear_and_bad_input` | `control_graph("sync", graph=g)` → `graph.py:1465` `g.sync_from_memory()` with no argument |
| `test_chat_never_raises_on_garbage` | the `"sync"` tail in its garbage list → same `control_graph("sync")` path |

The entry is identical in all three cases: `{"site":
"graph.sync_from_memory.import", "exc_type": "TypeError",
"message": "MemoryManager.__init__() missing 1 required positional
argument: 'context'"}`.

### Bisection — every test in the file alone, plain (no `NM_HOME`)

All 21 tests pass alone (exit 0). Journal starts ABSENT; the only
tree changes in the whole bisection are the journal writes below
(`runs/bisect.log`, `tNN_*.json` snapshots).

| Test | Result | Real-home journal |
|---|---|---|
| `test_add_and_get_node` | pass | ABSENT → ABSENT, 0 paths |
| `test_add_node_rejects_bad_type_and_empty_label` | pass | ABSENT → ABSENT, 0 paths |
| `test_list_nodes_filters_by_type` | pass | ABSENT → ABSENT, 0 paths |
| `test_add_edge_and_reject_bad` | pass | ABSENT → ABSENT, 0 paths |
| `test_disruption_propagation_depends_on` | pass | ABSENT → ABSENT, 0 paths |
| `test_disruption_propagation_blocks` | pass | ABSENT → ABSENT, 0 paths |
| `test_dependents_and_dependencies` | pass | ABSENT → ABSENT, 0 paths |
| `test_what_breaks_if` | pass | ABSENT → ABSENT, 0 paths |
| `test_critical_path` | pass | ABSENT → ABSENT, 0 paths |
| `test_critical_path_empty_graph` | pass | ABSENT → ABSENT, 0 paths |
| `test_clear_and_list_disrupted` | pass | ABSENT → ABSENT, 0 paths |
| `test_remove_node_removes_edges` | pass | ABSENT → ABSENT, 0 paths |
| `test_sync_from_tasks_idempotent` | pass | ABSENT → ABSENT, 0 paths |
| `test_sync_from_memory_with_fake_memory` | pass | ABSENT → ABSENT, 0 paths |
| **`test_sync_from_memory_never_raises`** | pass | **ABSENT → CREATED, 222 B, 1 entry** (sole tree change) |
| `test_disruption_alerts_first_consumer` | pass | byte-identical, 0 paths |
| `test_termux_profile_is_in_memory` | pass | byte-identical, 0 paths |
| `test_chat_add_link_disrupt_show` | pass | byte-identical, 0 paths |
| **`test_chat_breaks_path_clear_and_bad_input`** | pass | **222 → 405 B, +1 entry** (sole tree change) |
| **`test_chat_never_raises_on_garbage`** | pass | **405 → 588 B, +1 entry** (sole tree change) |
| `test_default_db_path_honours_nm_home` | pass | byte-identical, 0 paths |

Exactly three writers; the other eighteen are proven clean and were
left alone (widen-on-proof). Two near-misses worth recording:
`test_termux_profile_is_in_memory` uses a bare `WorldGraph(profile=
"termux")` but `__init__` forces `_in_memory=True` for the termux
profile, so no DB file is written; `test_default_db_path_honours_nm_home`
creates bare `WorldGraph()`s only under its own `monkeypatch` homes
and only *computes* the default path after `delenv("NM_HOME")` —
never writes. The journal after the bisection holds exactly the 3
entries above (`total: 3`, 588 B, sha `fae5912ac270`).

### The seam holds for each writer (isolated runs, before the fix)

Each writer alone under its own isolated `NM_HOME`
(`runs/before.log`, `w15_iso` / `w19_iso` / `w20_iso`): pass, real
home byte-identical (0 paths changed), and the isolated home's
`failures/planning.json` holds exactly 1 entry with the site and
message above. The writes follow `NM_HOME` — test-side isolation is
the fix, not a production change.

### No teardown-ordering trap in this file

Unlike slice 184's files, `test_world_graph.py` has no autouse
fixture and no fixture teardown that clears anything: the isolation
is a plain `monkeypatch.setenv` at the top of each writer test, and
nothing runs after the test that could resolve the home while the
env is restored. Nothing to re-order; the slice-184 trap does not
recur here.

## What changed

| File | Change |
|---|---|
| `tests/test_world_graph.py` | The three proven writers take `(tmp_path, monkeypatch)` and set `NM_HOME` to `tmp_path / "nmhome"` (+5 lines each, docstring noting the mechanism); `subprocess` / `sys` / `pathlib.Path` imports; guard test `test_sync_from_memory_tests_never_touch_real_home` (slice-182/184 shape: subprocess run of the three writers with `NM_HOME` unset, real-home journal byte-identical-or-absent incl. mtime; the subprocess env also prepends the repo root to `PYTHONPATH` so it imports this checkout, the slice-181 trap). (+51 / −3 total) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,264 → **53,265** (+1 guard), total lines 2,261,837 → **2,261,881** (+44 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,867; date/branch → 2026-12-19 `feat/games-classes-improve-slice185`. |
| `docs/CAPS_SWEEP_SLICE185.md` | This doc. |

No assertion weakened, no test skipped or deleted, no production
code touched, and nothing outside the one proven file was changed
(clock ratchet pin, layering file,
`test_dynamic_imports_are_frozen`, the census except the documented
regen, the slice-169 guard test, slices 170–184 fixes, the other
eighteen tests in this file — all untouched). No `.py` file was
added or removed between regen and commit.

## Before / after

### The three writers, alone, plain (no `NM_HOME`)

| | before (pristine base) | after |
|---|---|---|
| `test_sync_from_memory_never_raises` | pass, exit 0 — journal **ABSENT → CREATED 222 B, 1 entry** | pass, exit 0 — journal **ABSENT → ABSENT** (0 paths) |
| `test_chat_breaks_path_clear_and_bad_input` | pass, exit 0 — journal **222 → 405 B, +1 entry** | pass, exit 0 — journal **ABSENT → ABSENT** (0 paths) |
| `test_chat_never_raises_on_garbage` | pass, exit 0 — journal **405 → 588 B, +1 entry** | pass, exit 0 — journal **ABSENT → ABSENT** (0 paths) |

### The guard test

| | before (pristine base) | after |
|---|---|---|
| `test_sync_from_memory_tests_never_touch_real_home` | **FAILS** — proven on a base extraction (`git archive f2d5dc89`, `s185/base/`), guard code grafted onto the base test file with its imports, so the only base-vs-head difference under test is the three writers' isolation: `assert after == before` fails, journal 1,684 → 2,232 B (9 → 12 entries), sole tree change (`runs/base_proof.log`, `baseproof.xml`) | **passes** (`aguard`, alone and inside the full-file run); real home byte-identical in each |

### The file — `tests/test_world_graph.py` (21 tests before, 22 after)

| | before (pristine base) | after |
|---|---|---|
| plain (no `NM_HOME`) | **21 / 0 / 0** (`file_plain_before.xml`); journal 588 → 1,137 B (+3 entries) | **22 / 0 / 0** (`file_plain_after.xml`, +1 guard); journal **ABSENT → ABSENT** (0 paths) |
| isolated (`NM_HOME` set) | **21 / 0 / 0** (`file_iso_before.xml`); real home byte-identical; isolated journal holds the 3 entries (`total: 3`) | **22 / 0 / 0** (`file_iso_after.xml`); real home byte-identical; isolated journal **ABSENT** — the writers now record under their own tmp homes, and nothing else in the file writes the journal |

### The planning organ — 12 files

| | before (pristine base) | after |
|---|---|---|
| plain | **405 tests, 404 passed / 1 failed / 0 skipped** (`organ_plain_before.xml`); journal 1,137 → 1,684 B (+3 entries) | **406 tests, 405 passed / 1 failed / 0 skipped** (`organ_plain_after.xml`, +1 guard); journal **ABSENT → ABSENT** (0 paths) |
| isolated | **405 tests, 404 passed / 1 failed / 0 skipped** (`organ_iso_before.xml`); real home byte-identical; isolated journal `total: 3` | **406 tests, 405 passed / 1 failed / 0 skipped** (`organ_iso_after.xml`); real home byte-identical; isolated journal ABSENT (same reason as the file run) |
| the 1 failure, all runs | `test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged` — asserts `household_available() is False`, gets `True`; pre-existing, environment-dependent, unrelated, untouched | identical failure, same test, same assertion |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neigh_plain_before.xml`); journal byte-identical; 4 real-home paths changed: `failures/agency.json` 6,353 → 6,510 B, `failures/media-download-failures.json` 54,470 → 54,776 B, `failures/tools.registry.json` 53,627 → 53,775 B, `planning/world_graph.db` 925,696 → 937,984 B | **247 / 1 / 1** (`neigh_plain_after.xml`); journal **ABSENT → ABSENT**; same 4 paths: agency 6,510 → 6,668 B, media 54,776 → 55,081 B, tools 53,775 → 53,923 B, `world_graph.db` 937,984 → 942,080 B — correct plain-run behaviour, no `NM_HOME` means the real home *is* the default |
| isolated (`NM_HOME` set) | **248 / 0 / 1** (`neigh_iso_before.xml`); real home byte-identical (0 paths) | **248 / 0 / 1** (`neigh_iso_after.xml`); real home byte-identical (0 paths) |
| skip (all four runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

**The one neighbour failure is a slots flake, not this slice.**
`neigh_plain_after` fails
`test_slots_quickstart.py::SlotsQuickstartDmTests::test_fresh_table_bets_and_spins_in_one_command`:
`AssertionError: 980 not found in (300, 500, 780, 1380, 2380, 20380)` —
a random spin payout outside the test's enumerated totals. Proven
a flake, not a regression: it **passes alone, plain, at head**
(`slots_head_alone.xml`, exit 0) and **passes alone, plain, at base**
in the `s185/base` extraction (`slots_base_alone.xml`, exit 0),
real home untouched in both; it also passed in all three other
neighbour runs (plain-before, isolated-before, isolated-after).
This slice touches no neighbour file, so no neighbour behaviour
could have changed — the failure is the order/randomness flake the
slice brief anticipates.

### Ruff on the touched file

Base counts via `git show f2d5dc89:<path>` piped to ruff with
`--stdin-filename`, vs the worktree file after the edit.

| File | base | after |
|---|---|---|
| `tests/test_world_graph.py` | 1 (F401 `pytest` imported but unused) | 1 — identical |

The finding is pre-existing and untouched, out of scope. (The
`pytest` import stays unused: the isolation uses `monkeypatch` /
`tmp_path` fixtures, not the `pytest` module.)

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `logs/regen.txt`): test
functions 53,264 → **53,265** (+1 guard), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,837 → **2,261,881** (+44 counted),
`nomorals/` lines 1,471,867 (unchanged). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice185`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`). No stale figure remains in either doc
(grep for `53,264`, `2,261,837`, `slice184` returns nothing). No
`.py` file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s185/tmp`.

- Single attempt (`logs/doctor.log`, `logs/doctor.time`): exit code
  **0**, captured directly, 11:03:47 → 11:08:02 UTC (255 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–184. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s185/logs/doctor.log`.

## Leftovers

- **The plain neighbour run still rewrites four real-home paths**
  (`failures/agency.json`, `failures/media-download-failures.json`,
  `failures/tools.registry.json`, `planning/world_graph.db` — plain
  after: agency 6,510 → 6,668 B, media 54,776 → 55,081 B, tools
  53,775 → 53,923 B, `world_graph.db` 937,984 → 942,080 B). They
  already honour the seam (they land under an isolated `NM_HOME`),
  so the plain-run rewrite is correct behaviour, not a leak — but it
  is real-home churn on every plain run, carried from slices
  181–184. The planning journal itself is now clean: the plain
  organ run leaves it ABSENT.
- **The slots flake**
  (`test_fresh_table_bets_and_spins_in_one_command`, payout 980
  outside the enumerated totals) failed once in four neighbour runs
  and passes alone at head and at base — a probabilistic /
  order-dependent flake in the neighbour set, not this slice's
  work, left for a future slice to pin down (e.g. seed the spin or
  widen the expected totals).
- **The two commitment-sync `delenv` tests use the same fragile
  shape** (fixture teardown + `delenv("NM_HOME")`) and survive
  only because they patch `os.path.expanduser` via
  `monkeypatch.setattr`, which stays active through the teardown.
  If either test ever switches to a `patch(...)` context for the
  expanduser patch (the congestion/graph/route shape), it will
  start deleting the real-home journal the same way. The same
  one-line fixture-teardown fix would cover it; left untouched
  here because both tests are proven clean (widen-on-proof).
  Carried from slice 184.
- **Base-repro rows left in the real-home planning DBs** from
  slice 183 (probe rows `s183-*` / "probe flight") — unchanged,
  parent decides on cleanup. The neighbour base/after runs also
  appended ordinary graph rows to `world_graph.db` (925,696 →
  942,080 B across this slice's runs).
- `test_commitments_household_honest_when_unmerged` fails at
  base in this cell (household layer present; see the organ
  table) — pre-existing, unrelated, untouched.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base
  in this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–184's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched; this slice is only the
  three sync-from-memory tests plus their guard.
