# Caps sweep — slice 160: legal portfolio/regulatory default DBs honour NM_HOME

## What this slice did

Slice 123 left a pre-existing behaviour note: `legal/portfolio.py:_DEFAULT_DB`
was `~/.nomorals/legal/portfolio.db` regardless of `NM_HOME`, so the
portfolio tick read/wrote the REAL home even in an isolated-home drive —
slice 123's legal pin test had to patch `_DEFAULT_DB` to a tmp path, and
asserted shape rather than count. This slice fixes the defect at its
cause: both legal stores' default DB paths now resolve lazily through the
repo's existing home-resolution seam (`nomorals/core/paths.py`,
`nm_path`), at construction time instead of import time. The same-shape
violation in the same organ (`legal/regulatory.py:_DEFAULT_DB`,
`~/.nomorals/legal/regulatory.db`) is fixed in the same slice; the
slice-123 pin test's patch is removed (it is now unnecessary), and two
new tests pin the behaviour. No other organ was touched.

Worktree `~/workspace/nomorals-2.0-gc-s160`, base `dd03db25` (slice 159
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s160/tmp`.
All pytest runs below used a sacrificial `HOME` plus an isolated
`NM_HOME` so no run touches the real home (the real
`~/.nomorals/legal/` was snapshotted before/after every probe and run:
untouched throughout — `portfolio.db` still 2026-12-14 19:37,
`regulatory.db` still 2026-12-12 07:44).

## Method

1. Read the slice-123 doc's pre-existing behaviour note and the legal
   pin test (`tests/test_layering.py::test_legal_tools_composition_pin`),
   then `nomorals/legal/portfolio.py` in full, every caller of the
   portfolio class/tick, and the legal organ's test files.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp dir
   (so `expanduser("~")` never points at the real home), import the
   portfolio module fresh and drive the portfolio tick the way slice
   123's pin test does.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and the slice-141 pattern
   (`characters/store.py:10,16` importing `nm_home`,
   `media/synth_backend.py:39,125` importing `nm_path`, both resolved
   at call time) is the pattern to extend, never duplicate.
4. Fixed production at the cause, removed the now-unnecessary pin-test
   patch, added two pinning tests, re-ran the probe (before/after),
   the legal organ tests, the standard 9-file neighbour set, the
   patching test file, ruff, the census regen, and doctor.

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s160/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py` (`probe_after.txt`,
base cases re-run in `probe_after_base.txt`); regulatory probe
`probe_reg_before.py` (`probe_reg_before.txt` / `probe_reg_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `portfolio._DEFAULT_DB` | `<sac-HOME>/.nomorals/legal/portfolio.db` | `<NM_HOME>/legal/portfolio.db` (= `nm_path("legal", "portfolio.db")`) |
| under NM_HOME? | **False** | **True** |
| tick (`run_portfolio_tick_once`) | `ok True, alerts 1` — tracked obligation found, but the DB file was created under `~` | `ok True, alerts 1` — same shape, DB file created under NM_HOME |
| files under NM_HOME | `[]` (none) | `['<NM_HOME>/legal/portfolio.db']` |
| files under HOME | `['<sac-HOME>/.nomorals/legal/portfolio.db']` | `[]` (none) |

The base run proves the defect end to end: with `NM_HOME` isolated,
the tick still wrote to `~` (in the real world, the real home — here
the sacrificial stand-in, so the real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical:
`portfolio._DEFAULT_DB` = `<HOME>/.nomorals/legal/portfolio.db` =
`nm_path("legal", "portfolio.db")`; tick `ok True, alerts 1`. The
default location is unchanged when `NM_HOME` is unset.

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import:

- `portfolio._DEFAULT_DB` at import: `<A>/legal/portfolio.db`;
  after the move: `<B>/legal/portfolio.db` — follows B, not A.
- `regulatory._DEFAULT_DB`: same, `<A>/legal/regulatory.db` →
  `<B>/legal/regulatory.db`.
- A fresh `ContractPortfolio()` construction wrote only under B
  (`['<B>/legal/portfolio.db']`); files under A: `[]`.

The old constant was evaluated at import time (frozen); the fix
resolves at construction/call time, so a test that sets `NM_HOME`
after import still gets the isolated path.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.legal.portfolio._DEFAULT_DB", <tmp>)` still wins
(patched read returns the tmp path, construction creates the patched
file); a plain `setattr` likewise; `del` restores the lazy default.
This is what keeps the slice-123 pin test's old patch shape and
`test_ten_packages_tier0.py::_tmp_dbs` working — neither was broken
by the change.

### Case 5 — explicit db_path wins (after only)

`ContractPortfolio(db_path=<explicit>)` creates the explicit file;
it is not the default. Unchanged behaviour, proven, not assumed.

### Regulatory (same shape, same organ)

Before: `regulatory._DEFAULT_DB` =
`<sac-HOME>/.nomorals/legal/regulatory.db`, not under NM_HOME;
constructing `RegulatoryWatch()` created the DB under `~`, nothing
under NM_HOME. After: `_DEFAULT_DB` =
`<NM_HOME>/legal/regulatory.db`, watch construction creates the DB
under NM_HOME, nothing under `~`.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` was a module-level constant evaluated at import time
  (`os.path.join(os.path.expanduser("~"), ".nomorals", "legal",
  "portfolio.db")`, `portfolio.py:61-63`; same shape at
  `regulatory.py:64-66`), consumed as the fallback at `:298`
  (`path = db_path or _DEFAULT_DB`, `regulatory.py:502`). Import-time
  evaluation is the cause: no later `NM_HOME` change can move it.
  The fix therefore had to be "resolve lazily via the seam", not
  "recompute at import".
- The seam is `nomorals/core/paths.py`: `nm_home()` reads `NM_HOME`
  at call time (default `~/.nomorals`), `nm_path(*parts)` joins
  under it. `legal` (L4) importing `core.paths` (L1) is layer-clean,
  and `core/paths.py` imports only `os`/`pathlib`, so no cycle. The
  seam already expresses the legal sub-path (`nm_path("legal",
  "portfolio.db")` = `<NM_HOME>/legal/portfolio.db`), so it needed
  no extension — and no second home-resolution helper was invented
  in the legal package.
- Consumers of `_DEFAULT_DB` (tree-wide grep): only the two modules
  themselves plus two test patch sites (`tests/test_layering.py`
  pin test, `tests/test_ten_packages_tier0.py::_tmp_dbs`). No other
  production consumer exists.
- Other paths the portfolio organ touches: the DB file is the only
  one — `sidecar_port("legal-portfolio", _DDL, ..., path)` takes the
  resolved path and returns `None` (native SQLite) when no ambient
  document store is resolved, so no sidecar/seed file lives anywhere
  else. The seeded-sample behaviour is preserved by construction:
  under an isolated home the tick reads the DB it just wrote there
  (new test asserts a tracked item is reported by `due_alerts()`).
- Same-organ sweep (`nomorals/legal/`): `expanduser` / `Path.home`
  hardcoding appears only in `portfolio.py` and `regulatory.py`
  (`aid.py` / `research.py` `_CORPUS_DIR` are relative to `__file__`,
  not the home — not a violation). Both are fixed here.
- Outside `legal/`, the same `_DEFAULT_DB` import-time-freeze shape
  exists in other organs (`commerce/price_history.py`,
  `health/challenges.py`, `marketing/competitor.py`,
  `marketing/guardrails.py`, `matching/batches.py`,
  `matching/questionnaire.py`, `social/profiles.py`,
  `social/voice_notes.py`, `travel/watchers.py`,
  `travel/whitelabel.py`, `triggers/saved_search.py`) — out of scope
  for this slice, listed in leftovers, not sprawled into.

## What changed

| File | Change |
|---|---|
| `nomorals/legal/portfolio.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("legal", "portfolio.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34` — legacy names stay importable and read the live value at access time); `__init__` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/legal/regulatory.py` | Same shape: `_default_db_path()` via `nm_path("legal", "regulatory.db")` + PEP 562 `__getattr__`; `__init__` uses `db_path or _default_db_path()`. |
| `tests/test_layering.py` | `test_legal_tools_composition_pin`: the two `mock.patch("nomorals.legal.portfolio._DEFAULT_DB", …)` blocks removed — the drive now runs unpatched against the isolated `NM_HOME` and asserts the same shape (`ok`, `alerts` present; regulatory `alerts 0`, `fetcher_wired False`); docstring + comments updated to say why no patch is needed. No assertion weakened, none skipped. |
| `tests/test_portfolio.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → default resolves under it; construction writes only there; tracked item reported by `due_alerts()`; explicit `db_path` wins; default unchanged when `NM_HOME` is unset. |
| `tests/test_legal_standalone.py` | New `test_regulatory_default_db_honours_nm_home`: same pin for the regulatory default (`import os` added for the `endswith` check). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,222 → **53,224** (+2 new tests), total lines 2,259,340 → **2,259,418**, `nomorals/` lines 1,471,467 → **1,471,499**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice160`. |
| `docs/CAPS_SWEEP_SLICE160.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

Both new tests were run in a pristine base extraction
(`git archive dd03db25`, `~/workspace/cap-sweep-scratch/s160/base-wt`,
only the two new test files copied in): they FAIL there
(`test_default_db_honours_nm_home` at `test_portfolio.py:228`,
`test_regulatory_default_db_honours_nm_home` at
`test_legal_standalone.py:298` — `_DEFAULT_DB` resolves under `~`,
not the tmp `NM_HOME`) and PASS after the fix
(`newtests_base.txt` / `newtests_after.txt`).

## Before / after

### Legal organ tests (10 files)

`test_legal_aid.py`, `test_legal_aid_failures.py`,
`test_legal_contracts_failures.py`, `test_legal_failures.py`,
`test_legal_regulatory_failures.py`, `test_legal_research.py`,
`test_legal_research_failures.py`, `test_legal_standalone.py`,
`test_legal_sweep.py`, `test_portfolio.py`.

| | before | after |
|---|---|---|
| collected | 288 | **290** (+2 new tests) |
| passed / failed / skipped | 288 / 0 / 0 | **290 / 0 / 0** |

### Neighbours — standard 9-file set (249 tests, slice 159 list)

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

### Own / patching test files

| file | before | after |
|---|---|---|
| `tests/test_ten_packages_tier0.py` (28 tests; patches both `_DEFAULT_DB`s via `_tmp_dbs`) | 27 passed / 1 failed | **27 passed / 1 failed — identical failure** (`test_learn_quiz_formats_real_but_start_honest`, a learn-quiz wording assertion, pre-existing: reproduces alone at base, unrelated to legal) |
| `tests/test_portfolio.py` + `tests/test_legal_standalone.py` (full files, after the ruff fix) | — | **34 tests, 0 failures** |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

5 files (`nomorals/legal/portfolio.py`,
`nomorals/legal/regulatory.py`, `tests/test_layering.py`,
`tests/test_portfolio.py`, `tests/test_legal_standalone.py`):

- Before (base blobs): **20 errors**, all pre-existing (SIM108 ×4,
  SIM118 ×4, SIM105 ×4, SIM102 ×1, F841 ×3, I001 ×2, F401 ×1,
  E401 ×1).
- After: **20 errors, identical code multiset** — nothing new.
  (One intermediate state had 6 new SIM300 Yoda findings on the new
  tests' `assert module._DEFAULT_DB == …` lines — ruff treats the
  SCREAMING_CASE attribute as a constant — fixed by binding the
  default to a lowercase local first; the two new tests were re-run
  after that fix and still pass.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s160/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s160/tmp`.

- Exit code: **0**, single attempt, ~253 s (~4.2 min, 21:14:56 →
  21:19:09 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 75.5GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s160/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs (see
  the diagnosis list: commerce, health, marketing ×2, matching ×2,
  social ×2, travel ×2, triggers). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- `tests/test_ten_packages_tier0.py::_tmp_dbs` still patches both
  legal `_DEFAULT_DB`s. The patches still work (override hook) and
  are now belt-and-braces rather than load-bearing; left as-is —
  removing them is churn on a shared fixture, not this slice's
  defect.
- `tests/test_portfolio.py::test_control_contracts_track_done`
  constructs `ContractPortfolio()` with the default path, so a plain
  run with no `NM_HOME` still writes a test obligation into the
  real home DB. That is pre-existing test hygiene, not production
  behaviour (production now honours `NM_HOME`); fixing the test to
  set an isolated home is a test-hygiene follow-up, not part of
  this slice.
- `test_ten_packages_tier0.py::test_learn_quiz_formats_real_but_start_honest`
  fails at base (learn-quiz wording) — pre-existing, unrelated,
  untouched.
- `test_stale_numbers.py` was failing at base (stale census) and is
  green after this slice's regen; the next slice that moves a census
  number must regen again with the same one-step command.

## Files changed

- `nomorals/legal/portfolio.py` — lazy default DB via `nm_path` +
  PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `nomorals/legal/regulatory.py` — same shape for the regulatory DB.
- `tests/test_layering.py` — pin-test patch removed (same assertions).
- `tests/test_portfolio.py`, `tests/test_legal_standalone.py` — 2 new
  NM_HOME pinning tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE160.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s160/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit),
  `probe_after_base.txt` (base cases re-run after the fix),
  `probe_reg_before.py` / `probe_reg_before.txt` /
  `probe_reg_after.txt` (regulatory before/after),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_before_after.txt` (real-home snapshots — untouched),
  `legal_before.txt` / `legal_before.xml` (288: 288/0/0),
  `legal_after.txt` / `legal_after.xml` (290: 290/0/0),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `tier0_before.txt` / `tier0_before.xml` (28: 27/1),
  `tier0_single_before.txt` (flake check: same failure alone),
  `tier0_after.txt` / `tier0_after.xml` (28: 27/1, identical),
  `newtests_after.txt` / `newtests_after.xml` (3: 2 new + pin test),
  `newtests_base.txt` (fail-on-base proof),
  `newtests_after2.txt` (2 new tests after the ruff fix),
  `touched_after.txt` / `touched_after.xml` (34: 34/0/0),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `ruff_before.txt` (3 files), `ruff_base_testfiles.txt` (5 base
  blobs: 20 errors), `ruff_after.txt` (5 files: 20 errors, identical
  codes), `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~253 s), `nm_home_doctor/` (fresh doctor
  home), `fakehome/` + `nmhome/` (sacrificial pytest homes),
  `base-wt/` (pristine-base extraction at `dd03db25` used for the
  fail-on-base check of the new tests), `tmp/` (pytest TMPDIR).
