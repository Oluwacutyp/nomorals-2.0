# Caps sweep — slice 203: `now` seam on the portfolio clock reads (`needs_attention` / `due_alerts` / `timeline`)

## What this slice did

Gives the 5 portfolio clock reads a `now` seam: the reads on
`needs_attention` / `due_alerts` / `timeline` (plus `attention_text`,
which shares them, and `check_all`, the scheduler host entry point
for `due_alerts`) in `nomorals/legal/portfolio.py`. Each method now
takes `now: float | None = None`, defaulting to the live clock, in
the organ's own seam shape (`Obligation.overdue` / `due_within`
already take exactly that parameter). Unset behaviour is
byte-identical (proven by diff, not asserted — see below).

The seam unblocks what slice 173 could not do: the 5 remaining
real-clock `due_at` seeds in `tests/test_portfolio.py` are frozen to
`MIDDAY_TS` and judged against the injected `now`, so the file reads
**0** direct clock reads and leaves the ratchet baseline entirely.
The clock ratchet moves 1,500/470 → **1,495/469** in the same commit,
the slice-147/148/149 way. No production file besides
`nomorals/legal/portfolio.py` was touched; no test skipped, no test
deleted, no `.py` file added or removed.

Worktree `~/workspace/nomorals-2.0-gc-s203`, base `05955284`
(slice 202 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s203/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (no leaks — see Real-home note), isolated runs used
scratch `HOME`/`NM_HOME`.

## Census — the 5 reads (all in `nomorals/legal/portfolio.py`)

Distinct clock-read *sites* on the three named paths. The
`Obligation.overdue()` default (`:243`, `time.time()`) is one site
exercised from two call sites (`attention_text` and `due_alerts`).

| # | Site | Function | Use |
|---|---|---|---|
| 1 | `:650` `now = _now()` | `timeline()` | display — `days_left = int((due_at - now) // 86400)` |
| 2 | `:676` `now = _now()` | `needs_attention()` | deadline — `cutoff = now + days*86400`, keeps `due_at <= cutoff` |
| 3 | `:1210` `o.overdue()` → `:243` default | `attention_text()` | staleness — OVERDUE vs due-in branch |
| 4 | `:1212` `(o.due_at - _now()) // 86400` | `attention_text()` | display — "in Nd" / "due today" |
| 5 | `:1227` `o.overdue()` → `:243` + `:1230` `_now()` | `due_alerts()` | staleness + display — "due in Nd day(s)" / "today" |

Checked and NOT on these paths, so out of scope and untouched:
`sla_status()` (called via `sla_breaches()` from `due_alerts`) reads
no clock; `obligations()` / `list_contracts()` read no clock. The
other `_now()` sites in the file are not on the three paths —
`mark_done` stamps (`:722`, `:725`), `_extract_obligations` (`:499`),
`renewal_pipeline` (`:890`), `roll_forward`/`confirm_obligation`
(`:1030`, `:1046`) — and stay live. `Obligation.due_within` (`:247`)
already had the seam; nothing calls it on these paths
(`needs_attention` inlines its cutoff).

Callers of the seamed methods (all call without `now`, so live):
`summary()` → `needs_attention(60)`; `control_contracts`
(`timeline()`, `attention_text(days)` — chat surface);
`nomorals/legal/jobs.py:207` → `check_all(portfolio, days=...)`
(scheduler job); `run_portfolio_check_once` → `check_all()`.

## Why a seam (per read), not a test-side freeze

Slice 173 proved a test-side freeze changes the production outcome
for these reads: the frozen "Later" seed enters the real 60d window
on 2027-03-03 (time bomb), and the frozen soon/upcoming seeds read
overdue against the real clock, passing only via the wrong branch.
The seam is the fix slice 173's own leftover named: "they can only
leave the baseline if production gains a `now` seam … or if the
window tests are rewritten to pin windows against an injected
clock." With the seam, the same tests pin the same branches against
a frozen instant — window pin, due-soon wording, upcoming wording,
due-tomorrow wording — deterministically and forever. Slice 201's
rejection does not apply here: there the seam would only make each
single render consistent while tap vs typed are two separate
commands; here the seam is exactly what makes the pinned branches
testable at one instant.

One deliberate non-seam: `summary()` keeps the live clock. It is a
chat render — like slice 201's ticket detail, a summary should show
live ages when the owner reads it, and two separate reads cannot
share an instant anyway. Its attention flag comes from
`needs_attention(60)` with no `now`, unchanged.

## The failure (at base, reproduced)

The pin tests fail on base — the seam does not exist:

```
E       TypeError: ContractPortfolio.timeline() got an unexpected keyword argument 'now'
E       TypeError: ContractPortfolio.needs_attention() got an unexpected keyword argument 'now'
E       TypeError: ContractPortfolio.due_alerts() got an unexpected keyword argument 'now'
E       TypeError: ContractPortfolio.attention_text() got an unexpected keyword argument 'now'
```

(`pin_before.xml`: 4 collected, 0 passed / 4 failed.)

And the coupling probe (`probe_coupling.py`, fixed absolute due
dates, `time.time` mocked to two values) proves the reads are
live-clock-coupled on base — same stored data, different clock,
different answers:

```
--- clock = MIDDAY_TS (2026-10-14 noon) ---
timeline days_left: [('Overdue item', -1), ('Due item', 5), ('Soon item', 30), ('Later item', 200)]
due_alerts(14): ['⏰ Overdue: Personal — Overdue item', '⏰ Personal: Due item — due in 5 day(s)']
--- clock = MIDDAY_TS + 100d ---
timeline days_left: [('Overdue item', -101), ('Due item', -95), ('Soon item', -70), ('Later item', 100)]
due_alerts(14): ['⏰ Overdue: Personal — Overdue item', '⏰ Overdue: Personal — Due item', '⏰ Overdue: Personal — Soon item']
COUPLED
```

## Fix

- `nomorals/legal/portfolio.py`: `timeline(*, include_done=False,
  now=None)`, `needs_attention(days=60, now=None)`,
  `attention_text(days=60, now=None)`, `due_alerts(days=14,
  now=None)`, `check_all(portfolio=None, days=14, now=None)` — each
  resolves `now = _now() if now is None else now` and threads it
  down (`attention_text` / `due_alerts` pass `now` to
  `needs_attention(days, now=now)` and `o.overdue(now=now)`;
  `check_all` passes it to `due_alerts`). One-line docstring note
  per method. No other behaviour changed.
- `tests/test_portfolio.py`: 4 new pin tests (`test_timeline_now_seam`,
  `test_needs_attention_now_seam`, `test_due_alerts_now_seam`,
  `test_attention_text_now_seam`) — same injected `now` pins exact
  values, a different `now` moves them (the seam is live, not
  vacuous), unset `now` still works. The 5 grandfathered seeds are
  frozen to `MIDDAY_TS` with `now=MIDDAY_TS` injected
  (`test_needs_attention_window`, `test_check_all_host_entry`,
  `test_summary_and_attention_text`,
  `test_default_db_honours_nm_home`), and three of them gain a
  wording assertion at the same strength-or-stronger so the test
  proves it exercises the branch slice 173 worried about
  ("in 5 day(s)", "in 20d", "in 1 day(s)"). The now-unused
  `import time` is removed. The slice-175 guard
  `test_control_contracts_plain_run_creates_no_real_home_db` is
  re-pinned 19 → 23 (the 4 new pin tests run in its subprocess;
  same strength, count only — see Before/after).
- `tests/test_no_direct_clock.py`: `tests/test_portfolio.py` leaves
  the baseline (5 → 0); the slice-173 grandfather comment is
  replaced by a slice-203 note pointing at this doc; header pin
  1,500/470 → **1,495/469**.

## Determinism proof (on the fixed code)

- **Frozen rig** (`probe_frozen_rig.py`): same injected `now`
  twice → byte-identical output across all five entry points;
  different `now` → different output. `RIG-PASS`.
- **Unset behaviour byte-identical**: `probe_coupling.py` re-run
  after the fix (no `now` passed anywhere) produces output
  identical to the base run, verified by diff
  (`UNSET-BEHAVIOUR-BYTE-IDENTICAL-TO-BASE`).
- **Pin tests**: 4/4 pass after (`pin_after.xml`); they failed 4/4
  on base.

## Before / after

### Pin tests (new)

| | before (base) | after |
|---|---|---|
| 4 tests | **0 passed / 4 failed** (`TypeError: ... unexpected keyword argument 'now'`) | **4 passed / 0 failed** |

### Own test file — `tests/test_portfolio.py`

| | before plain | before isolated | after plain (×3) | after isolated |
|---|---|---|---|---|
| collected | 21 | 21 | 25 | 25 |
| passed / failed / skipped | **21 / 0 / 0** | **21 / 0 / 0** | **25 / 0 / 0** (all three runs) | **25 / 0 / 0** |

The +4 are the new pin tests. Honest mid-step: the first three
after-runs each failed exactly one test — the slice-175 guard
`test_control_contracts_plain_run_creates_no_real_home_db`, on its
hard-coded `ran == 19` (the subprocess ran 23, failures+errors=0 —
the run itself was green). That is the guard doing its job: it
counts the file's tests. It was re-pinned to 23 at the same
strength with a slice-203 comment, and all four runs above are
after the re-pin. No other test moved.

### Clock ratchet — `tests/test_no_direct_clock.py` (2 tests)

| | before | after |
|---|---|---|
| in-file | **2 / 0** | **2 / 0** |
| live vs pinned total | 1,500 live vs 1,500 pinned (470 files) | **1,495 live vs 1,495 pinned (469 files)** |
| `tests/test_portfolio.py` | 5 live, baseline 5 | **0 live, out of the baseline** |

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before plain | before isolated | after plain | after isolated |
|---|---|---|---|---|
| collected | 250 | 250 | 250 | 250 |
| passed / failed / skipped | **250 / 0 / 1** | **250 / 0 / 1** | **250 / 0 / 1 — identical** | **250 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | same | same | same |

### Ruff on the touched files

Base blobs (`git show 05955284:<path>`) vs worktree files after:

| | base blob | after |
|---|---|---|
| `nomorals/legal/portfolio.py` + `tests/test_portfolio.py` + `tests/test_no_direct_clock.py` | **11 errors** (`ruff_base.txt`) | **11 errors, identical set** (`ruff_after.txt`) |

Identical before and after: `SIM108` ternary, 4× `SIM118`
`.keys()`, `F841` unused `params`, `SIM105` suppress in
`portfolio.py`; `F401` unused `pytest`, `SIM114` combine-if in
`test_no_direct_clock.py`; `I001` unsorted import block, `F401`
unused `PORTFOLIO_CHECK_ACTION` in `test_portfolio.py`. All
pre-existing (the `I001` block was already flagged at base; the
removed `import time` was inside no flagged block). Nothing on
the changed lines is new, and nothing outside scope was fixed.
(Only line numbers shifted in `portfolio.py`.)

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,309 → **53,319**, test files 2,561 (unchanged),
total files 5,868 (unchanged), total lines 2,263,230 →
**2,263,402**, `nomorals/` lines 1,472,237 → **1,472,274**
(3,280 files, unchanged). The +10 test functions are +4 from
this slice and +6 from slices 201–202, whose docs were never
re-pinned (the pin still said slice 200); this regen captures the
true current tree. Pasted into `README.md` (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch → 2026-12-19
`feat/games-classes-improve-slice203`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.xml`). No stale figure remains in either doc (grep
for `slice200`, `53,309`, `2,263,230`, `1,472,237` returns
nothing). No `.py` file was added or removed between regen and
commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s203/nm_home_doctor`, `HOME`
also isolated to `.../s203/doctor_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s203/tmp`.

- Exit code: **0**, single attempt, 258 s, captured directly from
  the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  no LLM provider configured (scripted mock provider), native libs
  (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`) not built
  — pure-Python fallbacks.
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–202. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s203/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy (the probes assert it in code). No run resolved to
the editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (`realhome_before.txt`, 8,699 files)
and after. Diff: **0 files added, 0 removed** — the plain runs
leaked nothing into the real home (the slice-175 guard tests do
their job; the neighbours plain runs wrote nothing new either).
No file was moved or deleted.

## Leftovers

- `summary()` stays on the live clock by design (chat render —
  see "Why a seam"). If a caller ever needs a frozen summary, it
  can call `needs_attention(days, now=...)` directly; threading
  `now` through `summary()` itself is a separate, unrequested
  decision.
- The other `_now()` sites in `portfolio.py` (`mark_done` stamps,
  `_extract_obligations`, `renewal_pipeline`, `roll_forward`) are
  not on the `needs_attention` / `due_alerts` / `timeline` paths
  and stay live — each is its own later slice if a seam is ever
  wanted there.
- The remaining 1,495 pinned reads are untouched; this slice
  converts exactly the 5 portfolio reads in its scope.
- The forbidden anchors (`planning_p9.py:286`,
  `scheduler_section_b.py:288`) were not touched.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base
  in this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–173's leftovers too).

## Files changed

- `nomorals/legal/portfolio.py` — the `now` seam on `timeline`,
  `needs_attention`, `attention_text`, `due_alerts`, `check_all`.
- `tests/test_portfolio.py` — 4 new pin tests; 5 seeds frozen to
  `MIDDAY_TS` with injected `now` (+3 wording assertions);
  `import time` removed; slice-175 guard re-pinned 19 → 23.
- `tests/test_no_direct_clock.py` — `tests/test_portfolio.py`
  leaves the baseline; header pin 1,500/470 → 1,495/469.
- `README.md` (3 spots), `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE203.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s203/` —
  `probe_coupling.py` + `probe_coupling_after.txt` (coupling proof
  + unset-behaviour byte-identity), `probe_frozen_rig.py`
  (determinism rig), `regen.txt`, `ruff/` (base blobs + base/after
  ruff output), `runs/` (`portfolio_before/before_iso`,
  `portfolio_after_1/2/3`, `portfolio_after_iso`, `pin_before`,
  `pin_after`, `ratchet_before/after`,
  `neighbours_before/before_iso/after/after_iso` `.txt/.xml`,
  `stale_after.txt/.xml`), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_before/` + `iso_nmhome_before/` +
  `iso_home_after/` + `iso_nmhome_after/` (isolated portfolio
  homes), `iso_home_nb/` + `iso_nmhome_nb/` + `iso_home_nb2/` +
  `iso_nmhome_nb2/` (isolated neighbours homes),
  `nm_home_doctor/` + `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` (real-home
  snapshots, identical), `tmp/` (pytest TMPDIR).
