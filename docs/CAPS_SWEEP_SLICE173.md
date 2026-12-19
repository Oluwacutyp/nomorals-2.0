# Caps sweep — slice 173: close the slice-167 clock-ratchet failure (test_portfolio.py 10 reads vs baseline 9)

## What this slice did

The one pre-existing failure carried as-is since slice 167:

- `tests/test_no_direct_clock.py::test_no_direct_clock_reads_grow`
  — `tests/test_portfolio.py: 10 direct clock reads, above baseline 9`

It is green now, 2/2 in the ratchet file and 19/19 in
`tests/test_portfolio.py`, by fixing at the cause, not by weakening
the ratchet: 5 of the 10 reads were frozen-safe seeds and are now
`MIDDAY_TS` (from `tests.frozen_clock`), and the 5 that stay on the
real clock are re-pinned to a new baseline of **5** with a per-read
reason recorded in the baseline itself. No production file was
touched, no test skipped, no test deleted, no `.py` file added or
removed. The clock ratchet's pinned total moves with the fix
(1,504/470 → **1,500/470** — the live scan was 1,505 at base, the
+1 being exactly this file) and its header comment is re-pinned in
the same commit, the way slices 147–149 did it.

Worktree `~/workspace/nomorals-2.0-gc-s173`, base `5f140a21`
(slice 172 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s173/tmp`. All probes used a
sacrificial `HOME`.

## The failure (at base, reproduced)

Alone at base (`target_alone_before.xml`):

```
tests/test_no_direct_clock.py:871: AssertionError
E       AssertionError: tests/test_portfolio.py: 10 direct clock reads, above baseline 9 — use tests.frozen_clock instead
E       assert not ['tests/test_portfolio.py: 10 direct clock reads, above baseline 9 — use tests.frozen_clock instead']
```

In-file at base (`ratchet_before.xml`): 2 collected,
**1 passed / 1 failed** — only the grow test fails; the
`test_frozen_clock_fixture_is_clock_free` test passes.

The slice-167 label ("a static scan, unrelated to that slice's
work") was verified, not trusted: the failure is real, it is a
stale pin, and the 10th read is slice 160's — see Diagnosis.

## Diagnosis (with evidence, not the label)

### What the scan counts

`tests/test_no_direct_clock.py::_count_direct_clock_reads` is an
AST count of `time.time()` / `datetime.now()` / `datetime.today()`
calls (dotted forms only; bare `time()` and `perf_counter` /
`monotonic` are not counted). The baseline lives in that same
file: `BASELINE["tests/test_portfolio.py"] == 9`, pinned by slice
149 (`e80be205`, 2026-12-18 17:31 UTC). The ratchet fails when a
file's count grows above its pin. A full-tree live scan at base
(`_count_direct_clock_reads` over `tests/**/*.py`) gives
**1,505** live reads vs the pinned 1,504 — the +1 is exactly this
file, so the ratchet's own total corroborates the single-file
diagnosis.

### All 10 reads in tests/test_portfolio.py (line numbers at base)

Every read is a `due_at` seed passed to
`ContractPortfolio.track_obligation("", <desc>, time.time() ± N days)`:

| Line | Test | Seed | Disposition |
|---|---|---|---|
| 66 | `test_timeline_sorted` | `+90d` | **Converted** — ordering only |
| 67 | `test_timeline_sorted` | `+10d` | **Converted** — ordering only |
| 77 | `test_needs_attention_window` | `+30d` | **Stays real** — 60d window pin |
| 78 | `test_needs_attention_window` | `+200d` | **Stays real** — 60d window pin |
| 88 | `test_track_and_mark_done` | `+30d` | **Converted** — no time assertion |
| 113 | `test_due_alerts` | `−1d` | **Converted** — intentionally overdue |
| 121 | `test_check_all_host_entry` | `+5d` | **Stays real** — "Soon" within 14d |
| 129 | `test_summary_and_attention_text` | `+20d` | **Stays real** — upcoming within 60d |
| 168 | `test_control_contracts_track_done` | `+1d` | **Converted** — no time assertion |
| 233 | `test_default_db_honours_nm_home` | `+1d` | **Stays real** — due-tomorrow tick probe |

### Which read is the 10th, and why it was added

`git log --follow` on `tests/test_portfolio.py` has exactly two
commits: `e6a9545e` (Dec 8, the file's creation, 9 `time.time()`
reads) and `be6ba69d` (slice 160, Dec 18 21:19 UTC, "make legal
portfolio default DB honour NM_HOME via the home-resolution
seam"). Slice 160's diff adds one test,
`test_default_db_honours_nm_home`, and exactly one clock read —
line 233, `time.time() + 86400`, the probe item whose
`due_alerts()` assertion proves the tick reports the item tracked
under the isolated home. Slice 149 had pinned the file at 9 at
17:31 UTC the same day, ~4 hours *before* slice 160 landed, so
the baseline was never updated for the new read. That is the
whole failure: a stale pin, not a new clock-read class — the 10th
read is the same shape as the other 9.

### Why the 5 kept reads cannot be frozen (class (b))

Production judges every `due_at` against its own real clock with
no `now` seam (`nomorals/legal/portfolio.py`):

- `needs_attention(days)`: `now = _now()` (`time.time()`),
  `cutoff = now + days * 86400`, keeps `o.due_at <= cutoff`.
- `Obligation.overdue()`: `due_at < now`, default `now =
  time.time()`.
- `due_alerts()` / `timeline()` / `attention_text()`: `(due_at -
  _now()) // 86400` for the "due in N days" / "OVERDUE" wording.

A frozen `MIDDAY_TS` seed (2026-10-14 noon) therefore changes
the production outcome for any seed whose job is to sit in the
near future relative to *real* now:

- **Lines 77–78 (60d window pin).** The test's whole point is
  distinguishing +30d (inside the 60d window) from +200d
  (outside). Frozen, "Later" lands 2027-05-02 — still outside
  the real 60d cutoff (2027-02-16) *today*, but it enters the
  window the moment real now reaches **2027-03-03**, and the
  test then fails outright (`len(attn) == 2`). Freezing it
  plants a time bomb ~2.5 months out. The "Soon" seed is safe
  only by the same accident.
- **Lines 121 / 129 / 233 (soon/upcoming pins).** Frozen, each
  seed lands in the past relative to real now (2026-10-19,
  2026-11-03, 2026-10-15 vs real now Dec 18) and reads
  *overdue*, not soon/upcoming — so the assertions would pass
  only via the overdue branch and would never exercise the
  due-soon alert path (`due_alerts`' "due in {d} day(s)"
  wording) they exist to pin. That is a coverage weakening,
  not a conversion.

This was proven, not assumed, with an all-frozen probe
(`probe_allfrozen.xml`): a scratch copy of the file with all 10
reads replaced by `MIDDAY_TS` passes **19/19 today** — which is
exactly the trap. It passes *today* only because the frozen
dates happen to fall on the passing side of the real-clock
comparisons; the window test's margin expires 2027-03-03 and
the three soon/upcoming tests pass through the wrong branch.
Threading a `now` seam through `needs_attention` /
`due_alerts` / `timeline` would be a production API change in a
hygiene lane for a non-regression (H21 precedent) — the
real-clock comparison is correct behaviour, not a seam to add.

### Why the 5 converted reads are safe (frozen seeds)

- **Lines 66–67 (`test_timeline_sorted`).** Only the sort order
  of `due_at` is asserted (`due_ats == sorted(due_ats)`); the
  `days_left` values `timeline()` computes against the real
  clock are never asserted. Freezing both seeds to the same
  anchor preserves their order exactly.
- **Line 88 (`test_track_and_mark_done`).** No time-dependent
  assertion at all — only the obligation count, `mark_done`,
  and the empty list afterwards. (`mark_done` stamps `done_at`
  from the real clock, unasserted.)
- **Line 113 (`test_due_alerts`).** The seed is intentionally
  overdue (`−86400`); `MIDDAY_TS − 86400` is past on *both*
  clocks, so it takes the same overdue branch in production on
  either clock — the slice-149 "frozen past seed" precedent.
  It stays past on the real clock forever, since the frozen
  date is fixed and real now only moves forward.
- **Line 168 (`test_control_contracts_track_done`).** Only the
  obligation id and `"Marked done"` are asserted; no time
  comparison is involved.

No read is a wait/duration (no `time.monotonic()` conversion
applies — nothing here waits), and the scan does not miscount:
the AST count (10) matches the grep count (10 `time.time()`
lines, no `datetime.now`/`today` in the file). The forbidden
anchors (`test_planning_p9.py:286`,
`test_scheduler_section_b.py:288`) are not in this file and
were not touched.

### The fix

- `tests/test_portfolio.py`: `from tests.frozen_clock import
  MIDDAY_TS` (the same import shape as `test_mongo_p5.py:114`,
  `test_gapfix_topic_engine.py:31`); lines 66–67, 88, 113, 168
  now use `MIDDAY_TS ± N * 86400`. No test body, assertion, or
  production file changed.
- `tests/test_no_direct_clock.py`: `"tests/test_portfolio.py":
  9 → 5`, with a grandfather comment above the entry recording
  each of the 5 remaining reads (line, test, and reason), and
  the header pin re-derived: 1,504/470 → **1,500/470**.
  The ratchet stays full strength: any growth above 5 in this
  file, or in any other file, still fails.

No new test was added: the ratchet test itself is the
regression test — it fails at base and passes after — and the
five converted tests pass both before and after (they are
existing tests whose seeds changed anchor, not new behaviour).
The fixed test files also pass 21/21 against pristine-base
production (`fixed_on_baseprod.xml`, fixed files copied into a
`git worktree` extraction of `5f140a21`), proving production
needed no change.

## What changed

| File | Change |
|---|---|
| `tests/test_portfolio.py` | `MIDDAY_TS` import; 5 frozen-safe `time.time()` seeds → `MIDDAY_TS` (lines 66–67, 88, 113, 168). The 5 real-clock-coupled seeds (77–78, 121, 129, 233) untouched. |
| `tests/test_no_direct_clock.py` | Portfolio baseline 9 → **5** with a per-read grandfather comment; header pin 1,504/470 → **1,500/470**. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): total lines 2,261,130 → **2,261,131** (+1 — the `MIDDAY_TS` import line; the 31 added lines in `test_no_direct_clock.py` are comments and do not count); test functions 53,247, test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice173`. |
| `docs/CAPS_SWEEP_SLICE173.md` | This doc. |

No production file was touched. No `.py` file was added or removed
between regen and commit.

## Before / after

### Target test — `tests/test_no_direct_clock.py::test_no_direct_clock_reads_grow`

| | before (base) | after |
|---|---|---|
| alone | **1 failed** (`target_alone_before.xml`): `tests/test_portfolio.py: 10 direct clock reads, above baseline 9` at `test_no_direct_clock.py:871` | **1 passed** (`target_alone_after.xml`) |
| in-file (2 tests) | **1 / 1** (`ratchet_before.xml`) | **2 / 0** (`ratchet_after.xml`) |
| live vs pinned total | 1,505 live vs 1,504 pinned | **1,500 live vs 1,500 pinned** (470 files, unchanged) |

### Touched file — `tests/test_portfolio.py` (19 tests, isolated `NM_HOME`)

| | before (base) | after |
|---|---|---|
| collected | 19 | 19 |
| passed / failed / skipped | **19 / 0 / 0** (`portfolio_before.xml`) | **19 / 0 / 0** (`portfolio_after.xml`) |

Both runs used an isolated `NM_HOME`
(`nm_home_portfolio_before` / `nm_home_portfolio_after`): the
file's `test_control_contracts_track_done` constructs
`ContractPortfolio()` with the default path and writes a test
obligation into the home DB — the known real-home write hygiene
leftover, **not** fixed here (out of scope) and unaffected by
this change: it wrote into the isolated home in both runs
(`nm_home_portfolio_before/legal/portfolio.db` exists; the
before run's home was isolated from the start, so no real-home
write happened in this slice). The neighbouring tests in the
file all passed before and all pass after; the five converted
seeds changed no test outcome.

### Neighbours — standard 9-file set (249 tests, slice 172 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base, base worktree at `5f140a21`) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **247 / 1 / 1** (`neighbours_before.xml`, 328 s) | **248 / 0 / 1** (`neighbours_after.xml`, 301 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) |
| failure | `test_open_table_rebets_and_spins` (slots) | — none |

The before-run's single failure is the known slots flake, not
this slice: `test_open_table_rebets_and_spins` expects the
payout line `'Ada: +500 🪙 (slots paid 2x on 500)'` but the run
produced `'(slots wager)'` instead. It passes alone at base
(`slots_alone_base.xml`) and alone at head
(`slots_alone_head.xml`), so it is order/timing-sensitive in
the full-file run and unrelated to a clock-seed change in an
untouched file. The failure sets are therefore identical in
substance — the after-run is strictly cleaner (248 passed vs
247), with the same single known skip in both runs — and the
one before-only failure is proven flaky at both ends, not a
regression.

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): `git show
5f140a21:<path>` extracted to scratch and ruffed, vs the
worktree files after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_portfolio.py` + `tests/test_no_direct_clock.py` | 4 findings (`ruff_base.txt`) | 4 findings, identical set (`ruff_after.txt`) |

Identical before and after: `F401` unused `pytest` import in
`test_no_direct_clock.py:31`, `SIM114` combine-if-branches in
`_count_direct_clock_reads`, `I001` unsorted import block in
`test_portfolio.py`, `F401` unused `PORTFOLIO_CHECK_ACTION`
import in `test_portfolio.py`. All four are pre-existing (the
`I001` block was already flagged at base; the new
`MIDDAY_TS` import sits inside that same already-flagged
block and adds no new rule). Nothing on the changed lines is
new, and nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test functions
53,247 → **53,247** (unchanged), test files 2,556 (unchanged),
total files 5,863 (unchanged), total lines 2,261,130 →
**2,261,131** (+1, the `MIDDAY_TS` import line; the re-pin comments
do not count as code lines),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged); files
unchanged otherwise (3,280 `nomorals/` files). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md` (date/branch →
2026-12-18 `feat/games-classes-improve-slice173`) in the same
commit, and `tests/test_stale_numbers.py` passes **7/7** after
regen (`stale_after.xml`). No stale figure remains in either doc
(grep for `slice172`, `2,261,130` returns nothing).
No `.py` file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s173/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s173/tmp`.

- Exit code: **0**, single attempt, ~334 s (04:46:22 →
  04:51:56 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 70.8GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–172. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s173/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base worktree runs) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).
(One tooling note: setting `HOME` to the sacrificial dir breaks
`~/.venv-s10` expansion, since `~` resolves from `HOME` — this
slice used absolute `/home/hatch/.venv-s10/...` paths throughout,
with `HOME=<sacrificial>` set only on the individual pytest
commands.)

## Leftovers

- `tests/test_portfolio.py::test_control_contracts_track_done`
  still constructs `ContractPortfolio()` with the default path and
  writes a test obligation into the real home DB when run plain
  with no `NM_HOME` — the known real-home write hygiene leftover,
  out of scope for this slice (the slice-160 test in the same file
  is the isolated-home shape it should follow). This slice's
  before/after runs both used an isolated `NM_HOME`, so no
  real-home write happened here.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–172's leftovers too).
- The 5 remaining real-clock reads in `test_portfolio.py` stay
  pinned with reasons; they can only leave the baseline if
  production gains a `now` seam on `needs_attention` /
  `due_alerts` / `timeline` (an H21-precedent production API
  change) or if the window tests are rewritten to pin windows
  against an injected clock. The frozen "Later" seed that would
  break on 2027-03-03 was *not* planted — the window test keeps
  its real-clock seeds.
- The slots flake `test_open_table_rebets_and_spins` failed once
  in the neighbours before-run at base and passes alone at both
  base and head; it is order/timing-sensitive and unrelated to
  this slice.
