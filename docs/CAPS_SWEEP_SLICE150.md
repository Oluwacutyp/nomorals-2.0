# Caps sweep — slice 150: slice-147 leftover, the `test_set_deadline_iso` time bomb

## What this slice did

Slice 147 recorded `test_set_deadline_iso` (in
`tests/test_planning_p9.py`, `GoalDeadlineTests`) as failing identically
before and after — "pre-existing time bomb: the `2026-12-01` deadline
is past relative to real now" — and slices 148/149 listed it as
pre-existing and untouched. This slice closes it, diagnosed with
evidence before any edit:

- **Production is not wrong.** `_parse_deadline("2026-12-01")` parses
  to exactly `datetime(2026, 12, 1).timestamp()` — local midnight on
  that day — and `set_deadline` accepts the past date and stores it,
  by design: past deadlines are how `overdue()` and the "overdue by"
  label work (`test_deadline_text` sets `time.time() - 3600` and
  expects `"overdue by"`). There is no past-date rejection to fix, and
  none was invented.
- **The test was wrong.** Its only time-sensitive assertion,
  `assertGreater(g.deadline, time.time())`, was true only while
  `2026-12-01` was still in the future. The test's intent is ISO
  parsing — "an ISO date string sets the deadline to that date" —
  and the assertion was a weak proxy for it that went stale on
  2026-12-01.
- **The fix is test-side, and it does not re-arm the bomb.** The ISO
  date is now derived from the goal's own `created_at` stamp
  (production's real now) + 30 days, so it is in the future at any
  run time; the original `assertGreater` assertion is kept verbatim,
  and a new exact-equality assertion pins the parse to local midnight
  on that day — strictly stronger than the old assertion, not weaker.
  No hardcoded date remains in the test's assertions, and the fix
  adds **no new clock read** (the ratchet still passes with the file
  at its pinned 7 reads), so no re-pin was needed.
- **No same-shape siblings.** `2026-12-01` is the only hardcoded ISO
  date used as a deadline anywhere in the tree (the other occurrences
  are flight dates, fixtures, comments, or dated notes in other
  features), and no other test in `test_planning_p9.py` uses a
  hardcoded date as a deadline. Nothing else was touched.

Worktree `~/workspace/nomorals-2.0-gc-s150`, base `e80be205` (slice 149
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe — the venv's editable install points at
`~/workspace/nomorals-2.0`, so every run sets
`PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s150/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE147.md` (the failure as recorded) and
   `docs/CAPS_SWEEP_SLICE149.md` (the neighbour set and the census
   regen procedure), the test (`tests/test_planning_p9.py:291-296`),
   and the production code it exercises
   (`nomorals/agents/goals.py`: `_parse_deadline` at `:161`,
   `GoalSystem.set_deadline` at `:576`, `overdue` at `:614`,
   `deadline_text` at `:622`).
2. Reproduced the failure alone at base, then probed the deadline
   behaviour directly (`probe_diagnosis.py`): past ISO date vs future
   ISO date vs exact parsed value, and whether production rejects a
   past deadline.
3. Checked the sibling surface: every `2026-12-01` in the tree, every
   `set_deadline` call in tests, and every date literal in
   `test_planning_p9.py`.
4. Checked the ratchet counter
   (`tests/test_no_direct_clock.py::_count_direct_clock_reads`, which
   counts only `time.time()` / `datetime.now()` / `datetime.today()`)
   before choosing the fix shape, so the fix adds no new read and
   needs no re-pin.
5. Fixed, then re-ran everything (target alone + its file, the
   ratchet, the 9-file neighbour set, the census gate, ruff, doctor),
   plus a time-proof run of the fixed test under clocks moved to
   2027, 2030, 2040 and 2099.

## Diagnosis, with probe evidence

### The failure at base

```
AssertionError: 1796083200.0 not greater than 1797615145.4321713
tests/test_planning_p9.py:296: AssertionError
```

`1796083200.0` is 2026-12-01 00:00 local; `1797615145.43` is the real
now at the run (2026-12-18 17:32). The parsed deadline is 17 days in
the past, so `assertGreater` fails.

### The probe (`probe_diagnosis.py`, log `logs/probe_diagnosis.txt`)

| Probe | Result |
|---|---|
| `_parse_deadline("2026-12-01")` | `1796083200.0` |
| `datetime(2026, 12, 1).timestamp()` | `1796083200.0` — **parse is exactly correct** |
| `parsed > time.time()` (the failing assertion) | `False` — the date is past, not mis-parsed |
| `set_deadline(g.id, "2026-12-01")` on a fresh goal | returns the goal, no raise; stored deadline `== parsed`; the goal then appears in `overdue()` |
| Future ISO date (`now + 30d`, `"2027-01-17"`) | parses exactly to that day's midnight and passes `assertGreater` |
| Candidate fix logic (date from `g.created_at + 30d`) | `deadline > now` **and** `deadline == midnight ts`, both `True` |

### Which side was wrong, and why

Production is right, on two independent pieces of evidence:

- **The parse is exact.** `_parse_deadline` handles `"%Y-%m-%d"` via
  `datetime.strptime(text, fmt).timestamp()` — local midnight on the
  given calendar day. The probe shows the output is bit-identical to
  an independently constructed `datetime(2026, 12, 1).timestamp()`.
  Nothing about ISO parsing is broken.
- **Accepting a past deadline is intended behaviour, not a missing
  rejection.** `set_deadline` raises only when the value is
  unparseable (`ts <= 0`); a parseable past date is stored, and the
  system then treats it as overdue — `overdue()` selects
  `0 < deadline < now`, and `deadline_text` renders `"overdue by …"`.
  The neighbouring test `test_deadline_text` depends on exactly this:
  it sets `time.time() - 3600` and expects `"overdue by"`. Adding a
  past-date rejection to production would break that test and the
  overdue machinery. So there is no production defect to fix, and the
  test's intent cannot be "past dates are rejected" — the test never
  asserted a raise, and the system never promised one.

The test was wrong: it asserted a property (`deadline > now`) that
was incidental to its intent (ISO parsing) and true only while its
hardcoded date was still future. The fix therefore changes the test's
input, not its assertion — and strengthens the assertion rather than
weakening it.

### The fix

```python
def test_set_deadline_iso(self):
    from datetime import datetime as _dt
    from datetime import timedelta as _td
    gs = self._gs()
    g = gs.create("D", plan=["a"])
    # The ISO date must sit in the future at any run time: derive it
    # from the goal's own creation stamp (production's real now),
    # never a hardcoded calendar date — a literal goes stale the day
    # it passes (this test's old "2026-12-01" did exactly that, so
    # its assertGreater failed from 2026-12-01 on). No new clock
    # read: created_at is already stamped by production, and the
    # date math below is pure calendar conversion.
    future = _dt.fromtimestamp(g.created_at) + _td(days=30)
    iso_date = future.strftime("%Y-%m-%d")
    g = gs.set_deadline(g.id, iso_date)
    assert g is not None
    self.assertGreater(g.deadline, time.time())
    # ... and it parses to exactly local midnight on that day.
    self.assertEqual(
        g.deadline,
        _dt(future.year, future.month, future.day).timestamp())
```

Why this shape, and not the alternatives:

- **Derived from `g.created_at`, not from `time.time()` /
  `datetime.now()`.** `GoalSystem.create` already stamps
  `created_at` from production's real clock, so the test reads no
  clock itself. A `datetime.now()` call in the test would add a
  direct clock read to the file (pinned at 7) and force a ratchet
  re-pin; `fromtimestamp` / `strftime` / the `datetime(...)`
  constructor are pure calendar conversions and are not counted by
  `_count_direct_clock_reads` (verified by reading the counter and
  by the ratchet passing unchanged after the edit).
- **Not a frozen clock.** Freezing would need to patch the shared
  stdlib `time` module object (production reads `time.time()`
  directly, with no injected clock on this path), which is heavier
  machinery than the defect warrants, and the ISO parse itself
  involves no clock at all — only the test's `assertGreater` does.
  Deriving the date removes the clock dependence from the input
  instead.
- **Not a later hardcoded date.** Moving the literal to 2027 or
  2099 would re-arm the same bomb with a longer fuse; the task
  forbids it, and the probe's control run shows the old literal
  failing at a 2030 clock.
- **The new `assertEqual` strengthens, not weakens.** The old test
  only checked the parsed value was somewhere in the future; the new
  test additionally checks it is exactly local midnight on the
  intended calendar day, so a parse that lands on the wrong day (or
  a wrong time of day) now fails. The original `assertGreater` is
  kept verbatim.

### Siblings checked, none fixed

- `grep -rn "2026-12-01" tests/ nomorals/` — the only deadline use
  is `test_planning_p9.py:294` (this test). The rest are flight
  departure dates (`test_itinerary.py`, `test_group_travel.py`,
  `test_mongo_p5.py`), a recall fixture, schedule parsing, dated
  owner-order comments, and a careers due-date display — different
  features, none of them a deadline that goes stale against the real
  clock. Out of scope by the task's same-file/same-feature rule.
- `grep -rn "set_deadline" tests/` — every other caller uses a
  relative spec (`"in 2d"`, `"in 5h"`, `"in 1h"`, `"in 3h"`,
  `"in 1d"`, `"in 6h"`), an epoch (`time.time() - 3600`, `MIDDAY_TS
  - 60` — intentionally overdue, always past, time-proof), or no
  date at all. No same-shape sibling exists.
- `test_tool_deadline_and_due_actions` (`:409`) uses `"in 5h"` and
  asserts `deadline > time.time()` — the same assertion shape, but
  with a relative input, so it cannot go stale.

## What changed

| File | Change |
|---|---|
| `tests/test_planning_p9.py` | `test_set_deadline_iso` only: ISO date derived from `g.created_at + 30d` instead of the hardcoded `"2026-12-01"`; original `assertGreater` kept; exact-midnight `assertEqual` added (+16/−1 lines, +7 non-blank non-comment lines) |
| `README.md`, `docs/SUITE_RUNTIME.md` | census regen: **2,259,185 → 2,259,192** non-blank non-comment lines, branch `slice149` → `slice150`; test-function count unchanged (53,221) |
| `docs/CAPS_SWEEP_SLICE150.md` | This doc. |

No production file touched. No cap/limit was touched. No test
assertion was weakened (one was added). No new test was added. No
clock read was added, so the ratchet `BASELINE` is untouched.

## Before / after

### Target test alone

| | before (base `e80be205`) | after |
|---|---|---|
| `test_set_deadline_iso` | **FAIL** — `AssertionError: 1796083200.0 not greater than 1797615145.4321713` (`target_before.xml`) | **PASS** (`target_after.xml`) |

### Its file

| | before | after |
|---|---|---|
| `tests/test_planning_p9.py` (53 tests) | 52 passed / **1 failed** / 0 skipped (`file_before.xml`) | **53 passed** / 0 failed / 0 skipped (`file_after.xml`) |

The single before-failure is the target; no other result moved.

### Ratchet (no new clock read)

| | before | after |
|---|---|---|
| `tests/test_no_direct_clock.py` (2 tests) | not run at base (base state: pinned 1,504/470 per slice 149) | **2 passed** / 0 failed / 0 skipped (`ratchet_after.xml`) |

`test_planning_p9.py` stays at its pinned 7 reads — the fix uses
only `fromtimestamp` / `strftime` / the `datetime(...)`
constructor, none of which `_count_direct_clock_reads` counts.

### Time-proof

The fixed test method was invoked directly under `time.time`
patched to far-future instants (`probe_timeproof.py`,
`logs/probe_timeproof.txt`):

| Fake now | Result |
|---|---|
| 2027-01-01 00:00 | **PASS** |
| 2030-06-15 12:00 | **PASS** |
| 2040-01-01 00:00 | **PASS** |
| 2099-12-31 23:59 | **PASS** |

Control: the old literal `"2026-12-01"` at fake 2030-06-15 gives
`deadline > now = False` — the old assertion would still fail
there. The fix is time-proof because the date is always
`created_at + 30 days`, whatever `now` is; no assertion depends on
an absolute date anymore.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–149 set.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1** |

Identical. No neighbour failure either side.

### Census gate

| | before (after the fix, before regen) | after regen |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **FAIL** — `'2,259,192 non-blank' not found in README.md` (`stale_before.txt`) | **7 passed** (`stale_after.xml`) |

Only the total-line count moved (2,259,185 → 2,259,192: the 7
non-blank non-comment code lines the fix added; the comment lines
don't count). Test functions, test files, total files,
`nomorals/` lines all unchanged. Regen via the documented one-step
script (`~/workspace/cap-sweep-scratch/s142/regen_census.py`,
`logs/regen_census.txt`).

### Ruff on touched file

- Before (base worktree, `tests/test_planning_p9.py`): **18 errors**.
- After (worktree, same file): **18 errors, identical findings** —
  only line numbers shifted by the +15-line edit. One intermediate
  finding (an `I001` on the combined `from datetime import datetime
  as _dt, timedelta as _td` line) was fixed by splitting it into two
  single-name imports, as ruff suggested, before the final count.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s150/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s150/tmp`.

- Exit code: **0**, single attempt, 229 s (3m49s), captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s150/logs/doctor.log`.

## Leftovers

- `test_pick_failed_download_keeps_list` (order-dependent) and
  `test_orchestrator_rejects_phantom_success_path` (order-dependent,
  fails alone at base) — pre-existing, not this slice's scope; neither
  occurred in this slice's runs.
- The known slots/computer_loop combined-run flakes — not this
  slice's scope; none occurred here.
- `test_stale_numbers.py` — the census goes stale on every
  line-count change by construction; the one-step regen
  (`~/workspace/cap-sweep-scratch/s142/regen_census.py <worktree>`,
  print-only — paste the printed lines into README.md and
  `docs/SUITE_RUNTIME.md`) is the documented remedy, applied here.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is not
  claimed — this VM only.

## Files changed

- `tests/test_planning_p9.py` — `test_set_deadline_iso` fix above.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE150.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s150/` —
  `probe_diagnosis.py` / `logs/probe_diagnosis.txt` (parse exact,
  past date accepted by design, candidate fix works),
  `probe_timeproof.py` / `logs/probe_timeproof.txt` (fixed test
  passes at fake 2027/2030/2040/2099; old literal fails at 2030),
  `target_before/after.xml|txt` (FAIL → PASS),
  `file_before/after.xml|txt` (53: 1F → 53: 0F),
  `ratchet_after.xml|txt` (2/2 PASS),
  `neighbours_before/after.xml|txt` (249: 0F → 249: 0F),
  `stale_before.txt` (FAIL) / `stale_after.xml` (7 passed),
  `logs/regen_census.txt` (2,259,185 → 2,259,192),
  `logs/ruff_before/after.txt` (18/18 identical),
  `logs/doctor.log`, `nm_home/`, `tmp/` (pytest TMPDIR).
