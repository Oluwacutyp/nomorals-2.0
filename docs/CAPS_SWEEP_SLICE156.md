# Caps sweep — slice 156: close the 3 pre-existing slice-149 touched-file failures

## What this slice did

Slice 149 ran its 35 touched files (1,708 tests) and recorded 3
failures, identical before/after its clock conversions, each proven
to fail alone at pristine base (`touched3_alone_base.txt`) and none
executing a converted wait loop. This slice closes all 3, each
diagnosed with evidence before any edit — and they do NOT share one
root cause:

- **T1 — `test_doctor_rebuild_path_produces_working_router`
  (`tests/test_audit_r23.py`) — the test's fixture was wrong.** It
  builds `Settings()` by hand, sets `provider = "mock"`, and
  expects `build_router` to register the mock. The mock is
  explicit-opt-in only: `load_settings()` normalizes an explicit
  `provider=mock` into `allow_mock_fallback=True`, and only that
  flag is forwarded to `build_provider`. The hand-built settings
  bypass the loader, so the mock never registers, the router holds
  only `ocr`, and chat fails. The fix sets the flag in the test —
  what the real `nm setup` path gets from the loader.
- **T2 — `test_no_unclassified_sidecar_modules`
  (`tests/test_mongo_p5.py`) — production was wrong (registry
  incomplete).** The mechanical scan finds two modules opening
  raw `sqlite3.connect` with no registry entry:
  `commerce/standalone.py` and `core/failure_registry.py`. Both
  are single read-only (`mode=ro`) consumers of other stores'
  files with no writes of their own — the exact shape of the
  existing `sidecar-readers` entry. The fix classifies both
  there, with the reason extended.
- **T3 — `test_corrupt_file_quarantined_and_fresh_boot`
  (`tests/test_phone_reliability.py`) — production was wrong.**
  `open_database` promises to quarantine the corrupt file "plus
  WAL/journal sidecars", but it closes the connection before the
  move loop — and closing the last connection deletes `-wal`/`-shm`
  (SQLite removes them on a clean close), while a corrupt main
  file refuses the checkpoint that was supposed to fold the WAL
  in first. The planted junk `-wal` was gone before the loop ran,
  so only 1 file was quarantined. The fix snapshots the sidecars
  (copy, not move — the handles are still open) after the
  checkpoint attempt and before the close; the move loop then
  moves whatever survives.
- **No assertion weakened, no test skipped, no new test added.**
  The existing tests already cover their contracts end to end;
  each failed only for the cause above. No new test earns its
  place: the mock opt-in is pinned by `load_settings`'s own
  normalization and by the registry tests, the reader
  classification is pinned by the drift-guard test itself, and
  the quarantine behaviour is pinned by the corrupt-DB test.

Worktree `~/workspace/nomorals-2.0-gc-s156`, base `643d632e`
(slice 155 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe — the
venv's editable install points at `~/workspace/nomorals-2.0`, so
every run sets `PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s156/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE149.md` (the 3 failure names as
   recorded, the H13 grandfather note) and
   `docs/CAPS_SWEEP_SLICE155.md` (doc structure, probe discipline),
   then the three failing tests and the production code each
   exercises (`build_router`/`kwargs_for` + `load_settings`
   normalization, `sidecars.uncovered_modules` +
   `scan_sidecar_modules`, `open_database` + `Database.close`).
2. Reproduced all 3 at base: each alone in the real home and in a
   clean `NM_HOME`, and each file's full run at base.
3. Probed each root cause separately before deciding which side
   was wrong: the mock router under four opt-in shapes (probe
   T1), the two modules' connects and ownership (probe T2), and
   the `-wal`'s fate at each stage of `open_database` (probe T3).
4. Fixed per diagnosis, then re-ran everything (each target alone
   clean + real, the 3 files together, the 9-file neighbour set
   before/after, the census gate, ruff, doctor).
5. The fixes add 23 non-blank non-comment lines (2,259,245 →
   2,259,268; `nomorals/` 1,471,461 → 1,471,483), so the census
   moved by exactly that — regenerated with the documented
   one-step `~/workspace/cap-sweep-scratch/s142/regen_census.py`
   and updated README/SUITE_RUNTIME in the same commit; no `.py`
   file was added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failures at base (each alone, real home — and clean home)

```
DoctorRouterFixTest.test_doctor_rebuild_path_produces_working_router
    self.assertTrue(resp.ok)
    AssertionError: False is not true
    tests/test_audit_r23.py:93
    (log: could not register provider mock: provider 'mock' requires
    an explicit opt-in ... no usable model provider configured —
    running model-less)

TestSidecarRegistry.test_no_unclassified_sidecar_modules
    assert uncovered == {"connect": [], "vector_sites": []}
    AssertionError: ... {'connect': ['commerce/standalone.py',
    'core/failure_registry.py'], 'vector_sites': []}
    tests/test_mongo_p5.py:230

CorruptDbTests.test_corrupt_file_quarantined_and_fresh_boot
    self.assertTrue(any(n.startswith("nomorals.db-wal.corrupt-")
    AssertionError: False is not true : wal sidecar quarantined,
    got: ['nomorals.db.corrupt-20261218-192817-27349-2c9220d2']
    tests/test_phone_reliability.py:267
    (log: quarantined 1 file(s))
```

### The probe table

| Probe | Result |
|---|---|
| T1 alone, real home (base) | **FAIL** at `:93` |
| T1 alone, clean home (base) | **FAIL** at `:93` |
| T2 alone, real home (base) | **FAIL** at `:230` |
| T2 alone, clean home (base) | **FAIL** at `:230` |
| T3 alone, real home (base) | **FAIL** at `:267`, quarantined 1 file |
| T3 alone, clean home (base) | **FAIL** at `:267` |
| T1 probe A (verbatim settings) | providers `['ocr']`, chat `resp.ok=False`, "no registered provider supports chat; registered: ocr(ocr)" |
| T1 probe B (+ `allow_mock_fallback=True`) | providers `['mock', 'ocr']`, `resp.ok=True` |
| T1 probe C (`load_settings` with `NM_LLM_PROVIDER=mock`) | `allow_mock_fallback=True`, providers `['mock', 'ocr']`, `resp.ok=True` |
| T1 probe D (env `NM_ALLOW_MOCK_PROVIDER=1`) | providers `['mock', 'ocr']`, `resp.ok=True` |
| T2 probe: scan | 74 connect modules; uncovered exactly the 2 |
| T2 probe: each module | 1 `sqlite3.connect`, all `mode=ro`, zero writes (`INSERT`/`UPDATE`/`DELETE`/`CREATE TABLE` absent), zero registry owners |
| T3 probe: staged `Database()` + `migrate()` | `-wal` present after `Database()`, after the raise, after the failed checkpoint — **gone after `close()`** |
| T3 probe: full `open_database` at base | `recovered=True`, "quarantined 1 file(s)", dir holds only `nomorals.db.corrupt-*` |
| T3 probe: full `open_database` after fix | "quarantined 3 file(s)" — main + `-wal` + `-shm` quarantined |
| T2 probe after fix | uncovered `{'connect': [], 'vector_sites': []}`; both modules owned by `sidecar-readers` |

### T1 — the test bypasses the loader seam that opts the mock in (test wrong)

- **The test asserts** (doctor rebuild path): what `nm setup`'s
  test step does — rebuild the router via `build_router` and chat
  successfully with the mock provider.
- **What actually happens:** `build_router` registers only `ocr`.
  `kwargs_for("mock")` forwards `allow_mock=True` to
  `build_provider` only when `llm.allow_mock_fallback` or
  `llm.mock_fallback_active` is set (`context.py:825-836`);
  `build_provider("mock")` without the opt-in raises, `add()`
  swallows the failure with the "requires an explicit opt-in"
  warning, and the chain boots model-less — chat then fails with
  "no registered provider supports chat".
- **Why production is right and the fixture is wrong:** the
  opt-in gate is the settled contract — a silent scripted mock
  answering as if it were a model is worse than an honest
  model-less boot (`LLMSettings.allow_mock_fallback` docstring,
  default off). The loader is the normalization point:
  `load_settings()` turns an explicit `provider=mock` (also
  `"offline"`/`"test"`) into `allow_mock_fallback=True`
  (`core/config.py:4132-4136`), and the empty-provider fallback
  records itself in `mock_fallback_active`. The real `nm setup`
  path reloads through `load_settings()` (`doctor.py:743`), so
  it always gets the flag. The test constructs `Settings()` by
  hand and sets `provider` directly, bypassing the loader — the
  only place in the suite that builds a mock router this way
  without the flag (every other mock-router test passes
  `allow_mock=True` to `build_provider` or sets the env flag).
  Probe B and C prove the flag alone is the difference: same
  settings + flag → mock registers, chat answers.
- **The fix** (test, `tests/test_audit_r23.py`):
  `settings.llm.allow_mock_fallback = True` beside the
  `provider = "mock"` line, with a comment citing the loader
  normalization. No assertion changed; the test still asserts
  the rebuild produces a working router that chats.

### T2 — two read-only consumers were never classified (production wrong: registry incomplete)

- **The test asserts** (drift guard): every module opening a raw
  `sqlite3.connect` outside `storage/` is covered by exactly one
  entry in `SIDECAR_STORES` — a new sidecar can never appear
  unclassified.
- **What actually happens:** the scan finds 74 connect modules;
  two are uncovered: `commerce/standalone.py` and
  `core/failure_registry.py`.
- **Why they are readers, not stores:** each has exactly one
  `sqlite3.connect`, both `mode=ro`, and neither file contains
  any write statement. `commerce/standalone.py::_sqlite_counts`
  counts rows read-only from the ported commerce-medusa
  (`stores.db`), commerce-cart-recovery (`cart_recovery.db`) and
  commerce-price-history (`price_history.db`) files for the
  `status` surface ("Status never creates files"); its durable
  commerce store goes through `CommerceStore`, not a raw connect.
  `core/failure_registry.py::_journal_state` runs read-only
  SELECTs against the pinned incident journal
  (`error_journal.db`, the `incidents` entry) for the failure
  status surface. That is the `sidecar-readers` verdict verbatim:
  "read-only consumers of other stores' files, owning no state
  of their own ... Their reads follow the target store's
  disposition" — the entry already holds the same shape for the
  healing ticket / repair pipeline reading the same incident
  journal. No new entry is needed, and no module is
  double-classified (both had zero owners).
- **The fix** (production, `nomorals/storage/sidecars.py`): both
  modules join `sidecar-readers`, and its reason gains the two
  reads with their target dispositions (ported commerce stores;
  pinned incidents journal). No other registry entry moves; the
  ported set is unchanged (checked: `test_ported_set_is_exactly_the_p5_ports`
  still passes in the full-file run).

### T3 — `close()` deletes the sidecars the quarantine promises to keep (production wrong)

- **The test asserts** (corrupt-DB quarantine): a corrupt main
  file plus a junk `-wal` sidecar are both quarantined
  (`nomorals.db.corrupt-*` and `nomorals.db-wal.corrupt-*`
  present), and a fresh migrated DB boots.
- **What actually happens:** only the main file is quarantined
  ("quarantined 1 file(s)"); no `-wal.corrupt-*` file exists.
- **Why production is wrong:** `open_database`'s own docstring
  promises "the file (plus WAL/journal sidecars) is moved aside".
  The quarantine loop does list `-wal`/`-shm`/`-journal` — but
  it runs after `database.close()`, and the staged probe shows
  the `-wal` present after `Database()`, after the failed
  `migrate()`, after the failed checkpoint, and **gone after
  `close()`**: closing the last connection to a WAL database
  makes SQLite delete `-wal`/`-shm`. The checkpoint that was
  supposed to fold WAL content into the main file first cannot
  run on a corrupt main file (it raises "file is not a database"),
  so for exactly the corrupt case the sidecar bytes are destroyed
  rather than preserved. The close-before-move order exists for
  Windows (an open file cannot be renamed there) — so the fix
  must not move before close; it must copy before close.
- **The fix** (production, `nomorals/storage/db.py`,
  `open_database`): after the best-effort checkpoint attempt and
  before `close()`, each existing sidecar is copied (not moved)
  to its quarantine dest, best-effort; the move loop then moves
  the main file plus whatever sidecar survives the close, skipping
  dests already snapshotted. Copy-then-close keeps the Windows
  rationale intact (nothing is renamed while handles are open)
  and preserves the bytes in both cases: when the checkpoint
  succeeds, the content is already folded into the quarantined
  main file; when it fails (corrupt), the copy is the only
  surviving record of the sidecar. The log count now counts
  copied sidecars too ("quarantined 3 file(s)" in the probe:
  main + `-wal` + `-shm`, the `-shm` being the one `Database()`
  itself created on open). No other `open_database` behaviour
  changes: healthy files return early, non-corrupt errors still
  raise, the `database is None` path (constructor raised) skips
  the snapshot and the move loop handles the sidecars as before.

## Before / after

### Target tests (each alone)

| Test | before, real home | before, clean home | after, real home | after, clean home |
|---|---|---|---|---|
| T1 `test_doctor_rebuild_path_produces_working_router` | **FAIL** `:93` | **FAIL** | **PASS** | **PASS** |
| T2 `test_no_unclassified_sidecar_modules` | **FAIL** `:230` | **FAIL** | **PASS** | **PASS** |
| T3 `test_corrupt_file_quarantined_and_fresh_boot` | **FAIL** `:267` | **FAIL** | **PASS** | **PASS** |

### The three files

| | before (base `643d632e`) | after |
|---|---|---|
| `tests/test_audit_r23.py` (27 tests) | 20 passed / **1 failed** / 6 skipped | **21 passed / 0 failed** / 6 skipped |
| `tests/test_phone_reliability.py` (50 tests) | 49 passed / **1 failed** / 0 skipped | **50 passed / 0 failed** / 0 skipped |
| `tests/test_mongo_p5.py` (478 tests) | 9 passed / **1 failed** / 468 skipped | **10 passed / 0 failed** / 468 skipped |
| 3 files together (555 tests) | — (not run at base) | **81 passed / 0 failed** / 474 skipped |

The 468 skips in `test_mongo_p5.py` are the mongod-gated tests
(no mongod in this cell), identical both sides.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–155 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree. Each side with a fresh scratch `NM_HOME`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. (Before run 197 s, after run 207 s.)

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **1 failed** — the fixes add 23 lines, the pinned count was stale | **7 passed** after the one-step regen (`stale_after.txt`) |

Only the total-line count moved (2,259,245 → 2,259,268:
net +15 code lines in `nomorals/storage/db.py` (the T3 snapshot
block), net +7 in `nomorals/storage/sidecars.py` (the T2 reason
extension), +1 in the test — the T1 comment lines are
non-counted). Test functions, test files, total files,
`nomorals/` files all unchanged. README.md
("What's built" line, "Honest status" paragraph, Development
comment) and `docs/SUITE_RUNTIME.md` ("Current measured shape")
updated in the same commit; branch strings moved to
`feat/games-classes-improve-slice156`. No `.py` file was added
or removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| touched files (`tests/test_audit_r23.py`, `tests/test_mongo_p5.py`, `tests/test_phone_reliability.py`, `nomorals/storage/db.py`, `nomorals/storage/sidecars.py`) | 29 errors | **29 errors** |

The 29 after-errors are the identical pre-existing findings, only
shifted by the inserts (`db.py` SIM105 `:3389` → `:3398`;
`test_audit_r23.py` findings +8 lines). No new finding on any
line this slice changed.

## Boot check

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s156/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s156/tmp`.

- Exit code: **0**, single attempt, 257 s (4m17s), captured directly
  from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 76.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; yt-dlp / torch /
  transformers not installed (documented fallbacks).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s156/logs/doctor.log`.

## Leftovers

- None from this slice's scope: all 3 recorded slice-149
  failures are closed, and the 3 files are green together
  (555 tests, 0 failed).
- The slice-149 conversion backlog stands: 1,504 pinned clock
  reads across 470 files, plus the 22 sites left pinned there —
  untouched here, none of them touched by this slice's files.
- `test_set_deadline_iso`, `test_pick_failed_download_keeps_list`
  and `test_orchestrator_rejects_phantom_success_path` — the
  pre-existing order-dependent failures slices 147/148 recorded —
  untouched here, did not occur in this slice's runs.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s156/`: `logs/` (baselines,
probes, neighbours before+after XML, ruff, doctor log, regen
output), `nm_home/` (doctor home), `tmp/` (pytest TMPDIR),
`base-wt/` (`git archive` extraction of base `643d632e` for the
before-runs), `probe_t1.py` / `probe_t2.py` / `probe_t3.py` (the
diagnosis probes). Nothing in scratch is committed.
