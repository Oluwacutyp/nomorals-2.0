# Caps sweep — slice 174: re-pin the stale dropped-fraction test to the slice-29 configurable ceiling

## What this slice did

The one pre-existing failure carried as-is since slice 166:

- `tests/test_gapfix_airport_refresh.py::ValidationTests::test_high_dropped_fraction_fails`
  — `AssertionError: 'dropped' not found in ''` at `test_gapfix_airport_refresh.py:159`

It is green now, 1/1 alone and 17/17 in-file, by fixing at the cause:
the test pinned the old hard 5% dropped-fraction ceiling that slice 29
removed. The ceiling is now the configurable knob
`NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION`, unlimited (1.0) by default,
so the test sets the knob to its documented previous value (5%) and
keeps the identical assertion. No production file was touched, no test
skipped, no test deleted, no assertion weakened, no `.py` file added
or removed.

Worktree `~/workspace/nomorals-2.0-gc-s174`, base `5ad93102`
(slice 173 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s174/tmp`. All probes used a
sacrificial `NM_HOME`.

## The failure (at base, reproduced)

Alone at base (`target_alone_before.xml`):

```
tests/test_gapfix_airport_refresh.py:159: AssertionError
E       AssertionError: 'dropped' not found in ''
```

In-file at base (`file_before.xml`): 17 collected,
**16 passed / 1 failed** — only `test_high_dropped_fraction_fails`
fails; the other 16 tests in the file pass.

The slice-166 label ("validate_mapping, unrelated" to that slice's
work) was verified, not trusted: the failure is real, it is a stale
pin on a superseded contract, and the contract moved in slice 29 —
see Diagnosis.

## Diagnosis (with evidence, not the label)

### What the test builds

`test_high_dropped_fraction_fails` builds a dump of 6,000 good rows
(`_big_dump(6000)`, distinct 3-letter IATA codes) plus 6,000 bad rows,
every one of which carries IATA code `12X`. The probe
(`probe.py`, output `probe_before.txt`) prints the observable facts:

```
stats = {'total_rows': 12000, 'dropped': 6000, 'codes': 6000, 'countries': 676}
dropped fraction = 0.5
env NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION = None
configured_max_dropped_fraction() = 1.0
validate_mapping (default env) = ''
sample mapping entries: {'AAA': 'AA', 'AAB': 'AB', 'AAC': 'AC'}
bad-row code present in mapping? False
with NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION=0.05: 'dropped 6000 of 12000 rows (50.0% > 5%)'
```

Which entries drop, and why: all 6,000 bad rows drop because their
code `12X` is not 3 letters (`build_mapping` in
`nomorals/travel/refresh.py`: `len(code) != 3 or not code.isalpha()`
→ dropped). No good row drops: all 6,000 good codes survive in the
mapping (`codes == 6000`, `12X` absent). `build_mapping` is correct —
the mapping is exactly the 6,000 good codes. The test's first three
assertions (`total_rows == 12000`, `dropped == 6000`,
`codes == 6000`) all pass; only the final
`assertIn("dropped", validate_mapping(mapping, stats))` fails,
because `validate_mapping` returns `''` (valid).

### Why validation accepts a 50% dropped fraction

`validate_mapping` (`nomorals/travel/refresh.py:314`) checks the
dropped fraction against `configured_max_dropped_fraction()`, which
reads `NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION` and defaults to
**1.0** (accept anything). 0.5 ≤ 1.0, so the dump validates. The
module comment says it outright: the old hard values (50,000 rows,
5%) "stay as the documented previous ceilings" — they are history,
not the contract.

### When the contract changed

`git log -S` on `nomorals/travel/refresh.py`:

- `c32ec396` (slice 29, cap sweep round 7, Dec 15) removed the hard
  constants `_MAX_ROWS = 50000` and `_MAX_DROPPED_FRACTION = 0.05`
  and replaced them with the registered caps
  `NM_TRAVEL_REFRESH_MAX_ROWS` (0 = unlimited) and
  `NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION` (1 = accept any). That
  is the user's standing rule — no hard caps; any limit that
  remains must be user-configurable with unlimited as the default.
- The test was written against the old hard 5% ceiling and was
  never updated when slice 29 moved the ceiling.

### The new contract is pinned elsewhere, and passes

`tests/test_i18n_location_travel_standalone.py::test_refresh_caps_configurable`
pins the new contract and passes at base and after:

```python
assert configured_max_rows() == 0  # unlimited by default
assert configured_max_dropped_fraction() == 1.0
# A 60k-row dump is no longer refused by the old 50k ceiling.
```

So this is class **(c)** — behaviour genuinely changed, the test
pins the old contract — not (a) production wrong (`build_mapping`
drops exactly the rows it should; the dropped-fraction computation
`dropped / total` is correct) and not (b) a stale fixture (the
fixture data is fine; what is stale is the ceiling it assumes).
Re-introducing a 0.05 default in production would break the
passing caps test and violate the user's no-hard-caps rule, so the
fix belongs on the test side only.

### The fix

`tests/test_gapfix_airport_refresh.py`:

- `import os` and `from unittest import mock` at the top.
- `test_high_dropped_fraction_fails` wraps the final assertion in
  `mock.patch.dict(os.environ, {"NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION": "0.05"})`,
  with a comment recording why (slice 29, default 1.0, pin at the
  documented previous 5%). The assertion itself —
  `assertIn("dropped", validate_mapping(mapping, stats))` — is
  unchanged, and the fixture, the stats assertions, and every other
  test in the file are untouched. The same 50% dropped fixture now
  exercises the same rule through the configured ceiling, at the
  same strength: with the knob at 5% the verdict is exactly
  `'dropped 6000 of 12000 rows (50.0% > 5%)'`.

No new test was added: the fixed test itself is the regression
test — it fails at base and passes after — and it passes 17/17
against pristine-base production (`fixed_on_baseprod.xml`, fixed
test file copied into a `git archive` extraction of `5ad93102`),
proving production needed no change.

## What changed

| File | Change |
|---|---|
| `tests/test_gapfix_airport_refresh.py` | `import os`, `from unittest import mock`; `test_high_dropped_fraction_fails` sets `NM_TRAVEL_REFRESH_MAX_DROPPED_FRACTION=0.05` via `mock.patch.dict` around the unchanged `assertIn("dropped", ...)` assertion, with an explanatory comment. (+11/−1 lines) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): total lines 2,261,131 → **2,261,136** (+5 — the 5 code lines: `import os`, `from unittest import mock`, and the 3-line `with mock.patch.dict(...)`; the comment lines do not count); test functions 53,247, test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice174`. |
| `docs/CAPS_SWEEP_SLICE174.md` | This doc. |

No production file was touched. No `.py` file was added or removed
between regen and commit.

## Before / after

### Target test — `tests/test_gapfix_airport_refresh.py::ValidationTests::test_high_dropped_fraction_fails`

| | before (base) | after |
|---|---|---|
| alone | **1 failed** (`target_alone_before.xml`): `AssertionError: 'dropped' not found in ''` at `test_gapfix_airport_refresh.py:159` | **1 passed** (`target_alone_after.xml`) |
| in-file (17 tests) | **16 / 1** (`file_before.xml`) | **17 / 0** (`file_after.xml`) |
| fixed test file vs pristine-base production | — | **17 / 0** (`fixed_on_baseprod.xml`, `git archive 5ad93102` extraction) |

### Travel organ files exercising `validate_mapping`

`tests/test_gapfix_airport_refresh.py` and
`tests/test_i18n_location_travel_standalone.py` (the only two files
that reference `validate_mapping`, by grep).

| | before (base) | after |
|---|---|---|
| `test_gapfix_airport_refresh.py` (17 tests) | **16 / 1** (`file_before.xml`) | **17 / 0** (`file_after.xml`) |
| `test_i18n_location_travel_standalone.py` (25 tests) | **25 / 0** (`travel_organ_before.xml`, 282 s) | **25 / 0** (`travel_organ_after.xml`, 271 s) |

### Neighbours — standard 9-file set (249 tests, slice 173 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base, `git archive 5ad93102` extraction) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`, 295 s) | **246 / 2 / 1** (`neighbours_after.xml`, 289 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) |
| failure | — none | `test_nonwager_loss_settle_is_byte_identical` and `test_poker_buyin_and_quit_cashout` (both `test_wager_integrity.py::CasinoDmTests`) — see below |

The after-run's two failures are the known wager flake, not this
slice: both tests are in `test_wager_integrity.py`, a file this
slice does not touch (the only changed file is the airport-refresh
test file, which shares no state with the wager engine — the env
knob it sets is scoped to one assertion via `mock.patch.dict` and
restored afterwards). Both tests pass alone at base
(`wager_alone_base.xml`) and alone at head (`wager_alone_head.xml`),
and the whole wager file passes 25/25 alone at head
(`wager_file_head.xml`, 31 s). The failures are cross-file
order/timing flakiness in the combined 9-file run (the same shape
as slice 173's slots flake, which failed once in the neighbours
before-run at base and passed alone at both ends): in the combined
run the first expects `coins == 15` but reads 30 (double credit)
and the second expects the 500-coin buy-in debited to 300 but reads
500. The failure sets are therefore identical in substance — the
before-run was clean this time, the after-run shows the flake, and
the flake is proven to pass alone at both ends, not a regression.

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson): `git show
5ad93102:tests/test_gapfix_airport_refresh.py` extracted to scratch
and ruffed, vs the worktree file after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_gapfix_airport_refresh.py` | 0 findings (`ruff_base.txt`) | 0 findings (`ruff_after.txt`) |

Identical before and after: no findings on either side. Nothing
outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test functions 53,247 → **53,247** (unchanged),
test files 2,556 (unchanged), total files 5,863 (unchanged),
total lines 2,261,131 → **2,261,136** (+5, the code lines of the
fix; the comment lines do not count),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-18 `feat/games-classes-improve-slice174`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains in
either doc (grep for `slice173`, `2,261,131` returns nothing).
No `.py` file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s174/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s174/tmp`.

- Exit code: **0**, single attempt, ~296 s (05:14:37 →
  05:19:33 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 70.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–173. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s174/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production run) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).

## Leftovers

- The wager flake `test_nonwager_loss_settle_is_byte_identical` /
  `test_poker_buyin_and_quit_cashout` (`test_wager_integrity.py`)
  failed in this slice's neighbours after-run and passes alone at
  both base and head (and the whole file passes 25/25 alone at
  head); it is cross-file order/timing flakiness in the combined
  9-file run, unrelated to this slice — the same shape as slice
  173's slots flake.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–173's leftovers too).
- `validate_coords` carries the same configurable dropped-fraction
  ceiling (`configured_max_dropped_fraction()`); no coords test
  pins the old 5% ceiling, so nothing there needed re-pinning —
  but any future coords test asserting a dropped-fraction failure
  must set the knob the same way.
