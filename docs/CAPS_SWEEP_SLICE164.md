# Caps sweep — slice 164: matching default DBs honour NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`matching/batches.py:_DEFAULT_DB` and
`matching/questionnaire.py:_DEFAULT_DB` were
`~/.nomorals/matching/<name>.db` regardless of `NM_HOME`, so a
default `DailyBatchStore()` / `Questionnaire()` — and the `/match`
chat drive, which constructs both bare — read/wrote the REAL home
even in an isolated-home drive. This slice fixes the defect at its
cause, in the exact slice-160/161/162/163 shape: both default DB
paths now resolve lazily through the repo's existing home-resolution
seam (`nomorals/core/paths.py`, `nm_path`), at construction time
instead of import time. One new test pins the behaviour for both
files (they share `tests/test_matching.py`, so one pin covering
both is the natural shape — slice-162's combined pin precedent).
No other organ was touched.

Worktree `~/workspace/nomorals-2.0-gc-s164`, base `9834e25e`
(slice 163 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161).
`TMPDIR=~/workspace/cap-sweep-scratch/s164/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated `NM_HOME`
so no run touches the real home (the real
`~/.nomorals/matching/` was snapshotted before/after every
probe and run: untouched throughout — `batches.db` still
2026-12-14 21:31:21, `questionnaire.db` still 2026-12-14
21:31:22).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md`,
   `docs/CAPS_SWEEP_SLICE161.md`,
   `docs/CAPS_SWEEP_SLICE162.md` and
   `docs/CAPS_SWEEP_SLICE163.md` and followed their fix shape
   exactly, then mapped `nomorals/matching/batches.py` and
   `nomorals/matching/questionnaire.py` in full and grepped the
   whole `nomorals/matching/` package for hardcoded
   `~/.nomorals`, `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import both modules fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already
   expresses every matching sub-path
   (`nm_path("matching", "batches.db")`,
   `nm_path("matching", "questionnaire.db")`), so it needed no
   extension, and no second home-resolution helper was invented.
4. Fixed production at the cause, added one pinning test,
   re-ran the probe (before/after), the matching organ tests,
   the standard 9-file neighbour set, the `test_mongo_p5.py`
   seam lane, the touched test file, ruff, the census regen,
   and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `batches.py:241` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/matching/batches.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `batches.py:289` `DailyBatchStore.__init__` (`path = db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/matching/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `chat.py:69-76` `_store` (chat drive) | Constructs `DailyBatchStore()` bare and `Questionnaire(owner=owner)` bare → frozen defaults | **FROZEN — fixed** by the store changes (no code of its own) |
| `questionnaire.py:129` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/matching/questionnaire.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `questionnaire.py:177` `Questionnaire.__init__` (`path = db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/matching/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `questionnaire.py` `owner` parameter | Owner scopes ROWS (the `owner` column / composite keys), never the file path — proven: `Questionnaire(owner="alice")` and `(owner="bob")` share the same default, and both write the one file | Not a violation — default stays owner-independent, unchanged |
| `tools.py:8` docstring (`~/.nomorals/matching/batches.db` / `questionnaire.db`) | Documentation of the default location — still true when `NM_HOME` is unset | Not a violation — unchanged (slice-162 `limits.py` docstring precedent) |
| `stable.py`, `failures.py`, `__init__.py` | No home path, no `expanduser` / `Path.home()` anywhere | Not a violation — nothing to fix |
| `batches.py` / `questionnaire.py` explicit `db_path="~/custom.db"` | NOT expanded by either module: `os.makedirs(os.path.dirname("~/custom.db"))` makes a literal `./~/` dir and SQLite creates `./~/custom.db` | Pre-existing behaviour, identical before and after (proven on base in `explicit_tilde_base.txt`) — not changed by this slice; only the *default* went through the seam, and the default is now absolute so it never reaches any `~` handling |

No other hardcoded home path exists in `nomorals/matching/` (grep:
`_DEFAULT_DB` / `expanduser` / `Path.home()` / `~/.nomorals`
appear only at the four sites above plus the `tools.py`
docstring).

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s164/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `batches._DEFAULT_DB` | `<sac-HOME>/.nomorals/matching/batches.db` | `<NM_HOME>/matching/batches.db` (= `nm_path("matching", "batches.db")`) |
| under NM_HOME? | **False** | **True** |
| `questionnaire._DEFAULT_DB` | `<sac-HOME>/.nomorals/matching/questionnaire.db` | `<NM_HOME>/matching/questionnaire.db` |
| under NM_HOME? | **False** | **True** |
| `DailyBatchStore()` + `add_candidate` | candidate `c1` stored — DB file created under `~`, nothing under NM_HOME | Same shape (`c1` round-trips) — DB created under NM_HOME only |
| `Questionnaire()` + `add_question` + `answer` | question added, answer recorded — DB under `~` | Same shape — DB under NM_HOME only |
| files under NM_HOME | `[]` (none) | `['matching/batches.db', 'matching/questionnaire.db']` |
| files under fake HOME | both `*.db` under `.nomorals/matching/` | `[]` (none) |

The base run proves the defect end to end: with `NM_HOME`
isolated, every matching default still resolved under `~` (in
the real world, the real home — here the sacrificial stand-in, so
the real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical for both paths:
`batches._DEFAULT_DB` =
`<HOME>/.nomorals/matching/batches.db` =
`nm_path("matching", "batches.db")`, and likewise
`questionnaire.db` under `<HOME>/.nomorals/matching/`. The
default location is unchanged when `NM_HOME` is unset.

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import:
both `_DEFAULT_DB`s follow B, not A, and a fresh
`DailyBatchStore()` after the move creates its DB only under B
(`['<B>/matching/batches.db']`; files under A from that store:
the two Case-1 files only). The base probe proves the old shape
did not move: both `_DEFAULT_DB`s stayed under `~` while
`nm_path` followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.matching.batches._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction
creates the patched file, patch exit restores the lazy default);
a plain `setattr` on questionnaire likewise; `del` restores the
lazy default. No test patch site for either module exists in the
tree (grep: none — the only `_DEFAULT_DB` patch sites are the
legal ones in `test_ten_packages_tier0.py`), but the hook keeps
the slice-160 shape so any future patch site keeps working.

### Case 5 — explicit db_path wins (after only)

`DailyBatchStore(db_path=<explicit>)` and
`Questionnaire(db_path=<explicit>)` create the explicit files;
neither is the default. Explicit `"~/custom.db"` is NOT expanded
by either module (literal `./~/custom.db` under the cwd) —
proven identical on base (`explicit_tilde_base.txt`) and after,
so this is unchanged pre-existing behaviour, not a regression.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` was a module-level constant evaluated at import
  time (`os.path.expanduser("~/.nomorals/matching/<name>.db")`,
  `batches.py:241`, `questionnaire.py:129`), consumed as the
  fallback at `:289` / `:177` (`path = db_path or _DEFAULT_DB`).
  Import-time evaluation is the cause: no later `NM_HOME` change
  can move it. The fix therefore had to be "resolve lazily via
  the seam", not "recompute at import".
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. Matching importing
  `core.paths` (L1) is layer-clean, and `core/paths.py` imports
  only `os`/`pathlib`, so no cycle. The seam already expresses
  both matching sub-paths, so it needed no extension — and no
  second home-resolution helper was invented in the matching
  package.
- Consumers of `_DEFAULT_DB` (tree-wide grep): only the two
  modules themselves. No test patch site exists.
- The store/chat paths touch the DB only through the resolved
  path — no behaviour change beyond the path (probe: add /
  answer shapes identical before/after).

## What changed

| File | Change |
|---|---|
| `nomorals/matching/batches.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("matching", "batches.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160–163); `__init__` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/matching/questionnaire.py` | Same shape: `_default_db_path()` via `nm_path("matching", "questionnaire.db")` + PEP 562 `__getattr__`; `__init__` uses `db_path or _default_db_path()`. |
| `tests/test_matching.py` | New `test_default_dbs_honour_nm_home`: NM_HOME set after import → both defaults resolve under it (equal to the seam paths); default construction + writes only there; owner-independent (a second owner shares the one file); explicit `db_path` wins; defaults unchanged when `NM_HOME` is unset. One test covers both files because both stores are tested in this one file (slice-162 combined-pin precedent). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,231 → **53,232** (+1 new test), total lines 2,259,763 → **2,259,839**, `nomorals/` lines 1,471,588 → **1,471,628**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice164`. |
| `docs/CAPS_SWEEP_SLICE164.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new test — fail-on-base verified

The new test was run in a pristine base extraction
(`git archive 9834e25e`, `~/workspace/cap-sweep-scratch/s164/base-wt`,
only the new test file copied in): it FAILS there
(`test_default_dbs_honour_nm_home` at `test_matching.py:301` —
`batches._DEFAULT_DB` resolves under `~`, not the tmp `NM_HOME`)
and PASSES after the fix (`newtests_base.txt` /
`newtests_after.txt`).

## Before / after

### Matching organ tests (6 files)

`test_matching.py`, `test_matching_batches_failures.py`,
`test_matching_questionnaire_failures.py`, `test_matching_sweep.py`,
`test_gapfix_matching_adapters.py`, `test_gapfix_matching_wiring.py`.

(Enumerated from the tree: every test file importing
`nomorals.matching.*`. `test_mongo_p5.py` also touches the
matching sidecar ports and is run separately as the seam lane
below; `test_reachability.py` / `test_ten_packages_expose.py`
only import the package and construct nothing with a default
path, and `test_ten_packages_tier0.py` constructs both stores
with explicit tmp paths — none of the three is in this set.)

| | before | after |
|---|---|---|
| collected | 143 | **144** (+1 new test) |
| passed / failed / skipped | 143 / 0 / 0 | **144 / 0 / 0** |

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / 0 / 1 | **248 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

### Matching seam lane — `test_mongo_p5.py`

| | before (in-worktree) | before (pristine base extraction) | after |
|---|---|---|---|
| collected | 478 | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

The in-worktree before run overlapped the first production edits
in wall-clock time, so it was re-run in the pristine base
extraction (`mongo_basewt.txt`): identical counts, confirming
the before value was not contaminated.

### Own / touched test files

| file | before | after |
|---|---|---|
| `tests/test_matching.py::test_default_dbs_honour_nm_home` (new test only) | — | passes (`newtests_after.txt`); fails on pristine base (`newtests_base.txt`) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

3 files (`nomorals/matching/batches.py`,
`nomorals/matching/questionnaire.py`, `tests/test_matching.py`):

- Before (base blobs, slice-161/162/163 lesson — compared
  against the base blob, not just the worktree before-run, and
  the two agree): **17 errors**, all pre-existing (UP031 ×16,
  UP037 ×1).
- After: **17 errors, identical code multiset** — nothing new
  (line numbers shifted by the added lines only). No finding
  touches any changed line or the new test.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s164/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s164/tmp`.

- Exit code: **0**, single attempt, ~245 s (~4.1 min, 22:45:30 →
  22:49:35 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 74.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–163. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s164/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs
  (slice 160's list, minus matching now done:
  `social/profiles.py`, `social/voice_notes.py`,
  `travel/watchers.py`, `travel/whitelabel.py`,
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- Importing `nomorals.marketing.send` creates
  `.nomorals/whatsapp_cost.db` under the current home (noted in
  slice 163) — the `social/whatsapp_cost` CostTracker default, a
  same-shape home default in the social organ, outside this
  slice's `nomorals/matching/` scope; same fix shape applies
  there.
- `nomorals/tools/` files with their own `~/.nomorals` fallbacks
  (noted in slices 161/162) remain outside this slice's scope.
- Explicit `"~/..."` db paths are NOT expanded by either matching
  store (a literal `./~/...` file is created) — pre-existing,
  identical before and after; expanding an explicit `~` would be
  a behaviour change for explicit paths, not this slice's defect.
- `test_stale_numbers.py` was failing at base (stale census) and
  is green after this slice's regen; the next slice that moves a
  census number must regen again with the same one-step command.

## Files changed

- `nomorals/matching/batches.py` — lazy default DB via
  `nm_path` + PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `nomorals/matching/questionnaire.py` — same shape for the
  questionnaire DB.
- `tests/test_matching.py` — 1 new NM_HOME pinning test covering
  both files.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE164.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s164/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit
  + unset + owner-independence),
  `explicit_tilde_base.py` / `explicit_tilde_base.txt` (explicit
  `~/...` is literal on base too),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` / `realhome_after_all.txt`
  (real-home snapshots — untouched),
  `matching_before.txt` / `matching_before.xml` (143: 143/0/0),
  `matching_after.txt` / `matching_after.xml` (144: 144/0/0),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.txt` / `mongo_before.xml` (478: 10/0/468),
  `mongo_basewt.txt` / `mongo_basewt.xml` (478: 10/0/468, pristine
  base extraction), `mongo_after.txt` / `mongo_after.xml` (478:
  10/0/468, identical),
  `newtests_after.txt` / `newtests_after.xml` (new test passes),
  `newtests_base.txt` / `newtests_base.xml` (new test fails on base),
  `ruff_baseblobs.txt` (3 base blobs: 17 errors),
  `ruff_before.txt` (3 files: 17 errors),
  `ruff_after.txt` (3 files: 17 errors, identical codes),
  `batches_base.py` / `questionnaire_base.py` /
  `test_matching_base.py` (base blobs for the ruff check),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~245 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome/` + `fakehome_after/` + `fakehome_doctor/` +
  `nmhome/` + `nmhome_after/` + `nmhome_b/` + `nmhome_after_b/`
  (sacrificial probe/pytest homes),
  `base-wt/` (pristine-base extraction at `9834e25e` used for the
  fail-on-base check and the mongo before re-check), `tmp/`
  (pytest TMPDIR).
