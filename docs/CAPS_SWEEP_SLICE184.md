# Caps sweep — slice 184: the slice-183 leftover — the planning failure-ledger tests delete the real home's `failures/planning.json`

## What this slice did

The slice-183 leftover, settled with evidence and fixed at the cause:
the planning failure-ledger tests' autouse fixture called
`clear_failures()` in its teardown while the test under it had deleted
`NM_HOME` — and fixture teardown runs *before* the `monkeypatch`
fixture undoes the deletion — so the clear resolved the store to the
real home and unlinked `~/.nomorals/failures/planning.json`. Six tests
in three files did this (two per file); the other two `delenv` tests
(commitment-sync) do not, because they patch `os.path.expanduser`
through `monkeypatch.setattr`, which stays broken through the teardown
and makes the best-effort clear swallow the failure. The journal itself
already honours the seam (`nomorals/core/failure_store.py`
`home_dir()`: `NM_HOME` first, else `~/.nomorals`, resolved fresh on
every operation) — proven by probe, so no production code was touched.
The fix is test-side only: each affected fixture's teardown re-points
`NM_HOME` at the isolated home (in a fresh `MonkeyPatch` context)
before clearing, and one guard test per file pins the real-home
journal byte-identical-or-absent across a subprocess run of the two
deleters with `NM_HOME` unset.
Classification: **test-isolation defect, fixed at the cause** — not a
production defect: the journal honours the seam, and the leak was the
fixture teardown assuming the env it set was still there.

Worktree `~/workspace/nomorals-2.0-gc-s184`, base `23d1dc31`
(slice 183 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s184/tmp`. The real
`~/.nomorals` was snapshotted (whole tree, 8,158 files) before
every run. The real-home `failures/planning.json` did not exist
when this slice started (slice 183's organ run had deleted it),
so the before-proof used a planted sacrificial copy (223 B,
`{"version": 1, "total": 7, ... "site": "s184-sacrificial-marker" ...}`,
sha `26f362493c6b`); it was removed at the end, restoring the
pre-slice state (`planning.json` ABSENT, tree 8,157 files).
No real-home file was deleted by the slice except the planted
copies, each deleted by the tests under study — that is the bug
being demonstrated — and the sacrificial copy itself at the end.

## Diagnosis — the journal's home resolution, and the bisection trail

### The journal honours the seam (production code, untouched)

`nomorals/planning/failures.py` binds one module-level
`_store = _failure_store.Store('planning')`; the store file is
`failures/planning.json`. `nomorals/core/failure_store.py`:

- `home_dir()` (line ~120): `raw = os.environ.get("NM_HOME") or "~/.nomorals"`;
  `Path(raw).expanduser()`. Docstring: "The path is resolved fresh on
  every operation (never cached), so tests can redirect stores with
  `NM_HOME` after import."
- `store_path(namespace)` → `home_dir() / "failures" / (namespace + ".json")`;
  `Store.path()` calls it fresh on every call; `Store.clear()` resolves
  the path fresh, then `path.unlink(missing_ok=True)` under the
  cross-process lock. Never raises.
- `clear_failures()` (`planning/failures.py:158`) clears the in-memory
  ring, resets the counter, sets `_loaded = True`, and calls
  `_store.clear()`.

Probe (`s184/probes` — inline in `runs/`, guard verified): with
`NM_HOME=<isolated>`, `record_failure('s184.seam-probe', ...)` lands
in `<isolated>/failures/planning.json` (total 1, site
`s184.seam-probe`); the real-home journal is byte-identical
(223 B, sha `26f362493c6b`, mtime unchanged). The journal already
honours the seam — the defect is purely that the tests delete
`NM_HOME` out from under the fixture teardown.

### The mechanism

Each of the four failure files has an autouse fixture:

```python
@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    pf.clear_failures()
    yield
    pf.clear_failures()
```

Each file also has two "home-resolution" tests that `delenv("NM_HOME")`
to pin the no-home degrade path (`Store.save` / `record_failure`
never raising when the home cannot be resolved). Pytest tears
fixtures down in reverse setup order, so `_isolated_home`'s teardown
runs **before** the `monkeypatch` fixture undoes the test's `delenv`.
In congestion/graph/route the tests patch `os.path.expanduser` only
inside a `patch(...)` / `MonkeyPatch.context()` block, which has
exited by teardown time — so the teardown `pf.clear_failures()` →
`_store.clear()` → `home_dir()` → `~/.nomorals` → unlinks the
real-home `failures/planning.json`. In commitment-sync the tests
patch `expanduser` via `monkeypatch.setattr`, which is still active
at teardown, so the clear's path resolution raises and the
best-effort clear swallows it — no deletion. That asymmetry is
exactly what the bisection shows.

### Bisection trail — each candidate test alone, plain (no `NM_HOME`), planted journal before/after

| Test | Result | Real-home journal |
|---|---|---|
| congestion `test_store_save_home_resolution_failure_never_raises_and_counts` | pass, exit 0 | **DELETED** (223 B → absent; sole tree change, 8158 → 8157 files) |
| congestion `test_ledger_record_home_resolution_failure_degrades_to_memory` | pass, exit 0 | **DELETED**, sole tree change |
| graph `test_store_save_home_resolution_failure_never_raises_and_counts` | pass, exit 0 | **DELETED**, sole tree change |
| graph `test_ledger_record_home_resolution_failure_degrades_to_memory` | pass, exit 0 | **DELETED**, sole tree change |
| route `test_store_save_home_resolution_failure_never_raises_and_counts` | pass, exit 0 | **DELETED**, sole tree change |
| route `test_ledger_record_home_resolution_failure_degrades_to_memory` | pass, exit 0 | **DELETED**, sole tree change |
| commitment-sync `test_store_save_home_resolution_failure_never_raises_and_counts` | pass, exit 0 | byte-identical (size/mtime/sha unchanged) |
| commitment-sync `test_ledger_record_home_resolution_failure_degrades_to_memory` | pass, exit 0 | byte-identical |
| control: congestion `test_ledger_api_record_recent_count_clear_format` | pass, exit 0 | byte-identical |

Six deleters, all in congestion/graph/route; the two commitment-sync
`delenv` tests and the control are proven clean and were left alone
(widen-on-proof: no sibling was touched without proof).

### Outer isolation does NOT protect these tests

One deleter (congestion store test) run under an isolated outer
`NM_HOME`: still **DELETED** the real-home journal, and nothing
landed under the isolated home (empty tree). The test's own
`delenv("NM_HOME")` defeats any outer isolation at fixture teardown
— the fix had to be in the fixture, not in how the suite is invoked.
The full 4-file run under isolated `NM_HOME` shows the same:
156 tests pass, journal DELETED, isolated home empty.

## What changed

| File | Change |
|---|---|
| `tests/test_planning_congestion_failures.py` | Fixture teardown re-points `NM_HOME` at the isolated home in a fresh `pytest.MonkeyPatch.context()` before `pf.clear_failures()` (+10 / −1); `tempfile` + `xml.etree.ElementTree as ET` imports; guard test `test_home_resolution_tests_never_touch_real_home` (slice-182 shape: subprocess run of the file's two deleters with `NM_HOME` unset, real-home journal byte-identical-or-absent incl. mtime). (+56 / −2 total) |
| `tests/test_planning_graph_failures.py` | Same fixture fix, same imports, same guard test for its two deleters. (+56 / −2) |
| `tests/test_planning_route_failures.py` | Same fixture fix, same imports, same guard test for its two deleters. (+56 / −2) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,261 → **53,264** (+3 guards), total lines 2,261,723 → **2,261,837** (+114 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,867; date/branch → 2026-12-19 `feat/games-classes-improve-slice184`. |
| `docs/CAPS_SWEEP_SLICE184.md` | This doc. |

No assertion weakened, no test skipped or deleted, no production
code touched, and nothing outside the three proven files was
changed (clock ratchet pin, layering file,
`test_dynamic_imports_are_frozen`, slice-169 guard logic,
slices 170–183 fixes, the commitment-sync file and the estimates
file — which has no `clear_failures` and no fixture — all
untouched). No `.py` file was added or removed between regen and
commit.

## Before / after

### The six deleters, alone, plain (no `NM_HOME`)

| | before (pristine base) | after |
|---|---|---|
| each of the 6, alone | **pass, exit 0 — and the planted real-home journal is DELETED** (223 B, sha `26f362493c6b` → absent; the only tree change) | **pass, exit 0 — real home byte-identical** (size/mtime/sha unchanged, 0 paths changed) |

### The three guard tests

| | before (pristine base) | after |
|---|---|---|
| `test_home_resolution_tests_never_touch_real_home` ×3 | **All 3 FAIL** — proven on a base extraction (`git archive 23d1dc31`, `s184/base/`), guard code appended to the base test files (with its `tempfile`/`ET` imports, so the guard itself runs identically): `assert after == before` fails with `assert None == b'{"version": 1, "total": 7, ... "s184-sacrificial-marker" ...}'` — the subprocess deleted the journal; each run's diff is `EXISTS → DELETED`, sole tree change. (First attempt at the proof failed with `NameError: tempfile` because the guard body had been appended without its imports; redone with the imports, so the only base-vs-head difference under test is the fixture teardown.) | **3 / 3 pass** (`cong_guard_after`, `graph_guard_after`, `route_guard_after`); real home byte-identical in each |
| the 2 commitment-sync `delenv` tests | pass, real home byte-identical (no guard added — proven clean) | unchanged, untouched |

### Their files — the 4 planning failure files (156 tests before, 159 after)

| | before (pristine base) | after |
|---|---|---|
| plain (no `NM_HOME`) | **156 / 0 / 0** (`fail4_before.xml`); journal **DELETED**, sole tree change | **159 / 0 / 0** (`fail4_after.xml`, +3 guards); real home **byte-identical** (0 paths changed) |
| isolated (`NM_HOME` set) | **156 / 0 / 0** (`fail4_iso_before.xml`); journal **DELETED** (outer isolation defeated), isolated home empty | **159 / 0 / 0** (`fail4_iso_after.xml`); real home **byte-identical**; isolated home holds the (cleared) fixture homes |

### The planning organ — 12 files

| | before (pristine base) | after |
|---|---|---|
| plain | **402 tests, 401 passed / 1 failed / 0 skipped** (`organ_before.xml`) | **405 tests, 404 passed / 1 failed / 0 skipped** (`organ_after.xml`, +3 guards) |
| isolated | — (not run before) | **405 tests, 404 passed / 1 failed / 0 skipped** (`organ_iso_after.xml`); **real home byte-identical** (0 paths changed) |
| the 1 failure, all runs | `test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged` — asserts `household_available() is False`, gets `True`; pre-existing, environment-dependent, unrelated, untouched | identical failure, same test, same assertion |
| real-home `failures/planning.json` in the plain organ run | **DELETED** (sole tree change) | **NOT deleted — but rewritten**: 223 B → 726 B (sha `26f362493c6b` → `dfd3f6678aae`). The rewrite appends 3 `graph.sync_from_memory.import` entries (see Leftovers). In the isolated organ run the same 3 entries land under the isolated home's `failures/planning.json` (total 3), real home untouched — the journal honours the seam; the plain-run rewrite is correct-behaviour churn, not the deletion bug. |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` (file list recovered from the slice-183
`neighbours_plain_before.xml`).

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neighbours_plain_before.xml`); journal byte-identical; 4 real-home paths changed: `failures/agency.json` 6,037 → 6,195 B, `failures/media-download-failures.json` 53,856 → 54,163 B, `failures/tools.registry.json` 53,331 → 53,479 B, `planning/world_graph.db` 921,600 → 925,696 B | **248 / 0 / 1** (`neighbours_plain_after.xml`); journal byte-identical; same 4 paths: agency 6,195 → 6,353 B, media 54,163 → 54,470 B, tools 53,479 → 53,627 B, `world_graph.db` 925,696 B (same size, sha changed) — correct plain-run behaviour, no `NM_HOME` means the real home *is* the default |
| isolated (`NM_HOME` set) | **248 / 0 / 1** (`neighbours_iso_before.xml`); **real home byte-identical** (0 paths changed); journals + `world_graph.db` land under the isolated home | **248 / 0 / 1** (`neighbours_iso_after.xml`, rerun after the first attempt was killed mid-run by a service restart — see below); **real home byte-identical** (0 paths changed); journals + `world_graph.db` land under the isolated home |
| skip (all four runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |
| no slots/computer_loop/wager flake in any of the four runs | — | — |

Note: the first `neigh_iso_after` attempt was killed mid-run by a
runtime service restart (the `after.sh` driver died at 57% through
that run, no xml written); it was re-run standalone
(`rerun_neigh_iso_after.sh`, `runs/after_rerun.log`) and completed
cleanly with the numbers above. No other run was affected.

### Ruff on the touched files

Base counts via `git show 23d1dc31:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `tests/test_planning_congestion_failures.py` | 4 (E402 ×3 imports-after-`ROOT`, I001 unsorted `nomorals` imports) | 4 — identical |
| `tests/test_planning_graph_failures.py` | 3 (E402 ×3) | 3 — identical |
| `tests/test_planning_route_failures.py` | 3 (E402 ×3) | 3 — identical |

All findings are pre-existing and untouched, out of scope. The
added `tempfile` / `xml.etree.ElementTree` imports introduced no
new finding (they sit in the sorted stdlib block).

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `logs/regen.txt`): test
functions 53,261 → **53,264** (+3 guards), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,723 → **2,261,837** (+114 counted),
`nomorals/` lines 1,471,867 (unchanged). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice184`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (run together with the slice-169 guard test,
4/4 — 11/11 in `stale_guard_after.xml`). No stale figure remains
in either doc (grep for `53,261`, `2,261,723`, `slice183` returns
nothing). No `.py` file was added or removed between regen and
commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s184/tmp`.

- Single attempt (`logs/doctor.log`): exit code **0**, captured
  directly, 10:23:40 → 10:27:50 UTC (250 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–183. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s184/logs/doctor.log`.

## Leftovers

- **The plain organ run still appends to the real-home
  `failures/planning.json`.** After the fix the journal survives
  the organ run (no longer deleted), but the plain run rewrites it
  223 B → 726 B with 3 `graph.sync_from_memory.import` entries:
  `test_world_graph.py::test_sync_from_memory_never_raises`
  calls `g.sync_from_memory(None)`, the default `MemoryManager`
  import fails (`MemoryManager.__init__() missing 1 required
  positional argument: 'context'`), and `graph.py:1101` records
  the failure — `test_world_graph.py` has no `NM_HOME` isolation,
  so in a plain run the entry lands in the real home. That is the
  same class as the three journals' rewrite in the plain neighbour
  run: correct behaviour when `NM_HOME` is unset (the real home
  *is* the default, and the failure is a real one, recorded by
  design — the merge-write even preserved the sacrificial entry),
  just churn. The isolated organ run proves the seam holds: the
  same 3 entries land under the isolated home, real home
  byte-identical. Isolating `test_world_graph.py` (or the
  `sync_from_memory` default-manager path) is a separate slice's
  decision, not this one — this slice's scope was the deletion.
- **The two commitment-sync `delenv` tests use the same fragile
  shape** (fixture teardown + `delenv("NM_HOME")`) and survive
  only because they patch `os.path.expanduser` via
  `monkeypatch.setattr`, which stays active through the teardown.
  If either test ever switches to a `patch(...)` context for the
  expanduser patch (the congestion/graph/route shape), it will
  start deleting the real-home journal the same way. The same
  one-line fixture-teardown fix would cover it; left untouched
  here because both tests are proven clean (widen-on-proof).
- **The three failure journals are still rewritten by the plain
  neighbour run** (`failures/agency.json`,
  `failures/media-download-failures.json`,
  `failures/tools.registry.json` — plain after: 6,195 → 6,353 B
  etc.), plus `planning/world_graph.db` (sha change at the same
  size). They already honour the seam (they land under an
  isolated `NM_HOME`), so the plain-run rewrite is correct
  behaviour, not a leak — but it is real-home churn on every
  plain run, carried from slices 181–183.
- **Base-repro rows left in the real-home planning DBs** from
  slice 183 (probe rows `s183-*` / "probe flight") — unchanged,
  parent decides on cleanup. The neighbour base/after runs also
  appended ordinary graph rows to `world_graph.db` (921,600 →
  925,696 B across this slice's runs).
- `test_commitments_household_honest_when_unmerged` fails at
  base in this cell (household layer present; see the organ
  table) — pre-existing, unrelated, untouched.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base
  in this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–183's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched; this slice is only the
  three failure-ledger fixtures plus their guards.
