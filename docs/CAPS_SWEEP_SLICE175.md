# Caps sweep — slice 175: isolate the portfolio control tests from the real home DB

## What this slice did

The test-hygiene leftover from slices 160/173: two tests in
`tests/test_portfolio.py` constructed `ContractPortfolio()` on the
default path with no `NM_HOME` set, so a plain run wrote test data
into the real home DB (`~/.nomorals/legal/portfolio.db`). Both are
fixed at the cause, test-side only, with the file's existing
slice-160 isolation pattern (`monkeypatch.setenv("NM_HOME", ...)`
to a `tmp_path` home). No production file was touched, no test
skipped, no test deleted, no assertion weakened — every assertion
is unchanged, and the two tests still prove the same
control-contract behaviour (track → mark done → control surface
reflects it), now against a throwaway home instead of the real one.

The scope widened once, on proof, from the one named test to the
file's other default-path control tests: the sibling probe showed
`test_control_contracts_add` writes rows too, and a fresh-HOME
probe showed the read-only control tests still CREATE the real-home
DB file (construction opens it) even though they write no rows.
All seven default-path control tests are isolated now; the two new
guard tests pin both properties.

Worktree `~/workspace/nomorals-2.0-gc-s175`, base `f63f00dd`
(slice 174 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s175/tmp`. All probes used a
sacrificial `NM_HOME` except the deliberate plain runs, which are
the evidence.

## The write (at base, reproduced)

Real-home DB `~/.nomorals/legal/portfolio.db`, snapshot before any
run of this slice (snap.py: size/mtime/sha256/row counts):

```
size=49152 mtime=2026-12-19 02:58:13 UTC sha=9e6744953b0f4399
rows={'contracts': 9, 'obligations': 36, 'sla_terms': 0}
```

It already contained 9 done "Chat test item" obligations from
earlier slices' plain runs — the leak predates this slice.

Target test alone, plain, no `NM_HOME`
(`target_alone_plain_before.xml`, 1 passed):

```
size=49152 mtime=2026-12-19 05:21:19 UTC sha=940fe4ffa7961b7e
rows={'contracts': 9, 'obligations': 37, 'sla_terms': 0}
```

One new row: `('obl_3238c479c0', '', 'Chat test item',
1792065600.0, 1)` — due_at is `MIDDAY_TS + 86400`
(`MIDDAY_TS = 1791979200.0`, 2026-10-14 12:00 UTC), `done=1`
(the control surface's `done` marked it). Same test under an
isolated `NM_HOME`: 1 passed, real home byte-identical
(sha `940fe4ffa7961b7e`), isolated home got its own
`portfolio.db` (32,768 bytes) — the slice-160 lazy seam works,
so the fix is test-side isolation, not production.

Full file plain at base (`file_plain_before.xml`): 19/19 passed,
real home contracts 10 → 11, obligations 40 → 44
(sha `371f2599bff0e256` → `310698f4c32fa60e`) — the two writing
tests' combined effect. Full file isolated at base: 19/19,
real home untouched.

## Diagnosis (with evidence, not the label)

### What writes, and why

`control_contracts` (`nomorals/legal/portfolio.py:1353`)
constructs `ContractPortfolio()` on the default path on EVERY
call, and `ContractPortfolio.__init__` (`portfolio.py:318`)
resolves `db_path or _default_db_path()`. `_default_db_path()`
(`portfolio.py:63-78`, slice 160) resolves lazily through
`nm_path` at construction time (PEP 562 `__getattr__` for
`_DEFAULT_DB`), so a home set after import is honoured — the
production seam is correct. The test's `p = ContractPortfolio()`
and the control surface's internal `ContractPortfolio()` only
agree on the obligation because they share that default DB; with
`NM_HOME` pointed at a throwaway home they still share it, so the
test proves exactly the same thing in isolation. This is class
**test-side isolation** (slices 151/152/154 pattern), NOT a
production defect. No production behaviour changed.

### Sibling probe — each control test alone, plain, base

| test | real-home change | verdict |
|---|---|---|
| `test_control_contracts_summary` | none (sha identical) | read-only while DB exists |
| `test_control_contracts_add` | contracts 9 → 10, obligations 37 → 40, sha → `371f2599bff0e256` | **writes rows — same gap** |
| `test_control_contracts_attention` | none | read-only while DB exists |
| `test_control_contracts_timeline` | none | read-only while DB exists |
| `test_control_contracts_never_raises` | none | read-only while DB exists |
| `test_portfolio_bad_db_never_raises` | none | explicit bad path + read-only `control_contracts("")` |

### The fresh-HOME probe — why the read-only five were fixed too

`test_control_contracts_summary` alone with `HOME` pointed at an
empty scratch dir and `NM_HOME` unset CREATED
`<fakehome>/.nomorals/legal/portfolio.db`: `ContractPortfolio()`
construction always opens/creates the DB file (`makedirs` +
sqlite connect + DDL), even for a read-only call. So on any
machine where the real-home DB does not exist yet, all five
read-only control tests create it. Same root cause (default-path
construction with no `NM_HOME`), same one-line fix — scope
widened on this proof, as the slice brief allows.

## What changed

| File | Change |
|---|---|
| `tests/test_portfolio.py` | 7 default-path control tests take `(monkeypatch, tmp_path)` and set `NM_HOME` to `tmp_path / "nmhome"` before any `control_contracts` call, with a slice-175 comment each: `test_control_contracts_summary`, `test_control_contracts_add`, `test_control_contracts_attention`, `test_control_contracts_timeline`, `test_control_contracts_never_raises`, `test_control_contracts_track_done`, `test_portfolio_bad_db_never_raises`. Assertions untouched; the 5 slice-173 `MIDDAY_TS` seeds and the 5 re-pinned real-clock reads are untouched. Two new guard tests (below). (+132/−7 lines) |
| `tests/test_portfolio.py` (new) | `test_control_contracts_default_path_never_touches_real_home`: snapshots the real-home DB bytes+mtime, runs the two row-writing tests in a subprocess with `NM_HOME` unset, asserts exit 0, 2/2 ran clean (counted via junitxml — `-q`'s "2 passed" summary does not render when stdout is piped), and the real-home DB byte-identical (or still absent). |
| `tests/test_portfolio.py` (new) | `test_control_contracts_plain_run_creates_no_real_home_db`: runs the 19 non-guard tests in a subprocess under a fresh `HOME` with `NM_HOME` unset, asserts exit 0, 19/19 ran clean, and no `~/.nomorals/legal/portfolio.db` appears under that home. The two guards are `--deselect`ed in the subprocess — re-running a guard inside itself would nest forever (caught live: the first version recursed until killed; see below). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,247 → **53,249** (+2 guard tests), total lines 2,261,136 → **2,261,215** (+79 counted of +125 raw lines; blank/comment lines do not count), test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice175`. |
| `docs/CAPS_SWEEP_SLICE175.md` | This doc. |

No production file was touched. No `.py` file was added or
removed between regen and commit.

## Before / after

### Target test — `tests/test_portfolio.py::test_control_contracts_track_done`

| | before (base) | after |
|---|---|---|
| alone, plain (no `NM_HOME`) | **1 passed** AND wrote 1 row to the real home (obligations 36 → 37, sha → `940fe4ffa7961b7e`) | **1 passed**, real home byte-identical (`target_alone_plain_after.xml`; sha `310698f4c32fa60e` before and after) |
| alone, isolated `NM_HOME` | **1 passed**, real home untouched | **1 passed**, real home untouched |
| fixed test file vs pristine-base production | — | **21/21** in-file, plain (`fixed_on_baseprod.xml`, `git archive f63f00dd` extraction), real home untouched |

### Sibling writer — `test_control_contracts_add`

| | before (base) | after |
|---|---|---|
| alone, plain | **1 passed** AND wrote 1 contract + 3 obligations to the real home (9 → 10, 37 → 40) | **1 passed**, real home byte-identical (`add_alone_plain_after.xml`) |
| alone, isolated `NM_HOME` | **1 passed** | **1 passed** (with track_done, `target_add_isolated_after.xml`) |

### Guard tests

| | on pristine base | after |
|---|---|---|
| `test_control_contracts_default_path_never_touches_real_home` | **FAILS** (`guard_on_base.xml`): the base row-writers in its subprocess added 1 contract + 4 obligations to the real home (11 → 12, 44 → 48) | **1 passed** alone, plain (`guard_alone_after2.xml`); real home byte-identical |
| `test_control_contracts_plain_run_creates_no_real_home_db` | **FAILS** (`guards_on_base.xml`): the base control tests created the fake-home DB | **1 passed** alone, plain (`guard2_alone_after.xml`); real home byte-identical |
| both guards on base, together | both FAILED (`guards_on_base.xml`) | both passed (`guards_alone_after.xml`) |

The first guard version asserted `"2 passed" in result.stdout`
and failed even after the fix — `-q`'s summary line does not
render when stdout is piped (the task brief warns of this). Fixed
by counting ran/failed via the subprocess junitxml instead. The
first version of the second guard ran the whole file in its
subprocess including itself and recursed until killed (SIGTERM,
no stray processes left, real home untouched); fixed by
`--deselect`ing both guards in the subprocess (19 tests asserted).

### Full file — `tests/test_portfolio.py` (19 tests before, 21 after)

| | before (base) | after |
|---|---|---|
| plain (no `NM_HOME`) | **19/19** passed, real home +1 contract / +4 obligations (`file_plain_before.xml`) | **21/21** passed, real home byte-identical — sha `1e140c867187c7b5`, 12 contracts / 48 obligations before and after (`file_plain_after.xml`) |
| isolated `NM_HOME` | **19/19** passed, real home untouched (`file_isolated_before.xml`) | **21/21** passed, real home untouched (`file_isolated_after.xml`) |
| fixed file vs pristine-base production | — | **21/21**, plain, real home untouched (`fixed_on_baseprod.xml`) |

### Legal organ files

`tests/test_legal_standalone.py` and `tests/test_portfolio.py`
(the only files exercising the portfolio control surface).

| | before (base) | after |
|---|---|---|
| `test_legal_standalone.py` (15 tests) | **15/15** (`legal_before.xml`) | **15/15** (`legal_after.xml`) |
| `test_portfolio.py` (19 → 21 tests) | **19/19** plain + isolated | **21/21** plain + isolated, real home untouched in both |

### Neighbours — standard 9-file set (249 tests, slice-174 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base, worktree unmodified) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **247 / 1 / 1** (`neighbours_before.xml`, ~323 s) | **248 / 0 / 1** (`neighbours_after.xml`, ~267 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) |
| failure | `test_group_open_table_forced_win_pays_the_estate` (`test_slots_quickstart.py`) — the known slots flake (expects `slots paid 2x`, reads `slots wager`); **passes alone at base** (`slots_flake_alone_base.xml`) | — none |

The failure sets are identical in substance: the before-run's
single failure is the known slots flake (same shape as slice
173's), proven to pass alone at base, and it does not appear in
the after-run. No wager flake appeared in either run this time.

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson): `git show
f63f00dd:tests/test_portfolio.py` extracted to scratch and ruffed,
vs the worktree file after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_portfolio.py` | 2 findings (`ruff_base.txt`): I001 import sort, F401 unused `PORTFOLIO_CHECK_ACTION` | 2 findings (`ruff_after.txt`): identical I001 + F401 |

Identical before and after: both findings are pre-existing
(the import block and the unused import are untouched by this
slice). Nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,247 → **53,249** (+2, the guard tests), test files
2,556 (unchanged), total files 5,863 (unchanged), total lines
2,261,136 → **2,261,215** (+79 counted; the diff is +132/−7 raw
lines, blank and `#` comment lines do not count),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-18 `feat/games-classes-improve-slice175`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `slice174`, `53,247`, `53,248`,
`2,261,136`, `2,261,173` returns nothing). No `.py` file was
added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s175/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s175/tmp`.

- Exit code: **0**, single attempt, 329 s (05:35:47 →
  05:41:16 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 70.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–174. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s175/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).
The guard tests' subprocesses inherit the caller's environment
(PYTHONPATH included) and the test file's own
`sys.path.insert(0, <repo root>)` puts the right checkout first.

## Real-home DB: what this slice's verification added

The real-home DB is never deleted (per the slice brief). Its rows
grew during this slice's *before*-runs and base proofs, all of it
documented evidence, left in place:

| step | contracts | obligations |
|---|---|---|
| before any run of this slice | 9 | 36 |
| target alone, plain (before-fix proof) | 9 | 37 |
| sibling `add` probe, plain | 10 | 40 |
| full file plain, before | 11 | 44 |
| guard 1 on pristine base (first proof) | 12 | 48 |
| both guards on pristine base (final proof) | **13** | **52** |

Final state: size 49152, mtime 2026-12-19 05:50:58 UTC,
sha `cfebabfbbfb33440`, contracts 13, obligations 52,
sla_terms 0. Every run after the fix left it byte-identical.
The 9 "Chat test item" rows present before this slice (and the
3 more added by its before-runs) are test pollution from slices
≤175's plain runs — the guards added here exist so no future
plain run adds more.

## Leftovers

- The failure journal: a plain run of this file under a fresh
  HOME still writes `~/.nomorals/failures/legal.json` — 2 entries
  from `test_ensure_schedule_never_raises`
  (`portfolio.ensure_schedule._ensure`, `AttributeError: no
  list_jobs` / `'NoneType' object has no attribute 'list_jobs'`).
  That is the legal failure journal (`nomorals/legal/failures.py`)
  recording expected, test-induced failures by design — a
  different subsystem and a different file from the portfolio DB,
  so it is out of this slice's scope; the fresh-home guard asserts
  only the portfolio DB. A follow-up slice could decide whether
  the journal belongs under `NM_HOME` in tests too, or whether
  recording it is the intended behaviour.
- The wager flakes `test_nonwager_loss_settle_is_byte_identical` /
  `test_poker_buyin_and_quit_cashout` (`test_wager_integrity.py`)
  did not appear in either neighbours run this slice; the slots
  flake `test_group_open_table_forced_win_pays_the_estate`
  appeared in the before-run only and passes alone at base — both
  remain cross-file order/timing flakiness in the combined 9-file
  run, unrelated to this slice.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–174's leftovers too).
- Ruff on `tests/test_portfolio.py` still carries the 2
  pre-existing findings (I001 import sort, F401 unused
  `PORTFOLIO_CHECK_ACTION`) — untouched, out of scope.
