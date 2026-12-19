# Caps sweep — slice 171: close pre-existing health-drift ensure-idempotency failure

## What this slice did

The one pre-existing failure in `tests/test_gapfix_health_drift.py`,
carried as-is since slice 162:
`test_ensure_is_idempotent` (line 111). It is now green, 16/16 in
the file, by a test-side re-pin at the same strength — the test pinned
the old return-the-job contract, superseded by the slice-59
status-dict contract. No production file was touched, no assertion
weakened, no test skipped, no `.py` file added or removed. The only
census movement is +5 lines (the re-pin is 13 lines in, 1 out; 7 of
the added lines are comments), re-derived with the slice-142
one-step regen in the same commit.

Worktree `~/workspace/nomorals-2.0-gc-s171`, base `18833c35`
(slice 170 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s171/tmp`. All probes used a
sacrificial `HOME`.

## The failure (at base, reproduced)

`tests/test_gapfix_health_drift.py::test_ensure_is_idempotent`:

```python
def test_ensure_is_idempotent():
    from nomorals.health.drift import ensure_health_drift_job

    sched = _Sched()
    first = ensure_health_drift_job(sched)
    second = ensure_health_drift_job(sched)
    assert second == first
    assert len(sched.jobs) == 1
```

Alone at base: 1 failed (`idempotent_alone_before.xml`), line 111:

```
AssertionError: assert {'already_sch...tick__'}, ...} == {'already_sch...tick__'}, ...}

Omitting 5 identical items, use -vv to show
Differing items:
{'already_scheduled': True} != {'already_scheduled': False}
{'status': 'unchanged'} != {'status': 'created'}
{'scheduled': False} != {'scheduled': True}
```

Full file at base: 16 collected, **15 passed / 1 failed**
(`file_before.xml`). The only differing keys are the three status
fields — the job fields (name, spec, kind, payload, routine) are
identical, and there is exactly one stored job.

## Diagnosis (with evidence, not the label)

Slice 162 labelled this "fake-scheduler state". Verified from the
code, the probe, and the history — the label is wrong: the fake
models the real scheduler's seam faithfully. The test pins a
contract that no longer exists.

### Probe evidence (verbatim)

`~/workspace/cap-sweep-scratch/s171/probe_ensure.py`
(`probe_before.txt`): calls `ensure_health_drift_job` twice on
(a) a verbatim replica of the test's `_Sched` fake and (b) the
canonical `Scheduler` (real seam, in-memory DB), and prints both
returned dicts.

Fake `_Sched`:

```
first : {'name': 'health drift tick', 'spec': 'daily 07:00', 'kind': 'tool',
         'payload': {'tool': '__health_drift_tick__', 'args': {}},
         'routine': True, 'status': 'created', 'already_scheduled': False,
         'scheduled': True}
second: {'name': 'health drift tick', 'spec': 'daily 07:00', 'kind': 'tool',
         'payload': {'tool': '__health_drift_tick__', 'args': {}},
         'routine': True, 'status': 'unchanged', 'already_scheduled': True,
         'scheduled': False}
second == first: False
differing keys: ['already_scheduled', 'scheduled', 'status']
stored jobs after both calls: 1
fake stored row: {'name': 'health drift tick', 'spec': 'daily 07:00', ...}
status stamp leaked into stored row: False
```

Canonical `Scheduler` (real seam) — the same shape, with the same
three differing keys:

```
first : {'id': '01MA66T9VJ1XFVSMZH100523QN', 'name': 'health drift tick',
         'kind': 'daily', 'next_run': 1797663600.0, 'status': 'created',
         'changed': [], 'already_scheduled': False, 'scheduled': True,
         'enabled': True}
second: {'id': '01MA66T9VJ1XFVSMZH100523QN', 'name': 'health drift tick',
         'kind': 'daily', 'next_run': 1797663600.0, 'status': 'unchanged',
         'changed': [], 'already_scheduled': True, 'scheduled': False,
         'enabled': True}
second == first: False
differing keys: ['already_scheduled', 'scheduled', 'status']
stored jobs after both calls: 1
```

So `ensure` IS idempotent in the sense that matters — one stored
job, same id, same `next_run`, no re-creation — and `second == first`
is false on the real scheduler too. The fake is not the problem.

### Classification — (c) behaviour genuinely changed, test re-pinned

- **Not (a) production wrong:** the second call creates nothing,
  updates nothing, and returns `status="unchanged"` with
  `already_scheduled=True` — exactly the settled contract. The
  stored row carries no status stamp (slice-66 copy semantics hold
  on the duck path; the probe prints `False` for the leak check).
- **Not (b) fake wrong:** the fake's duck path returns the same
  status values as the canonical `Scheduler.ensure_job`
  (`nomorals/agents/scheduler.py:2203`, unchanged branch returns
  `{"id", "name", "kind", "next_run", "status": "unchanged", ...}`).
  The fake models the seam; the expectation is what is wrong.
- **It is (c):** the contract moved and the test pins the old one.
  When the test was written (Dec 8, `e6a9545e`),
  `ensure_health_drift_job` returned the stored job object itself
  on a spec match (`return job`), so `second == first` held by
  identity. The scheduler merge (`edaa14dc`) converted it to
  delegate to the canonical `ensure_job`
  (`nomorals/scheduler/ensure.py`), which returns a status dict.
  Slice 59 (`9759d863`, Dec 16) pinned that contract explicitly —
  "this returns a status *dict*, not the stored job object —
  identity across calls is not promised. … callers must compare by
  `id`/`status`, never by `is`" — and fixed four sibling registrar
  tests with the same shape of mistake
  (`test_gapfix_share.py`, `test_group_games.py`,
  `test_memory_burn_notes.py`, `test_travel_tracking.py`); this
  drift test is the fifth it missed. Slice 66 (`9a39e322`)
  then made the duck-path unchanged branch return a copy, not the
  stored row, so no status stamp leaks into storage.
- **The new contract is proven from production code + other passing
  tests:** `ensure_job`'s docstring, `Scheduler.ensure_job`'s
  created/unchanged returns, and the sibling idempotency pins that
  compare id/spec/status instead of whole dicts —
  `tests/test_scheduler_registrars.py:182`
  (`second["id"] == first["id"]`),
  `tests/test_gapfix_unified_scheduler.py:126`,
  `tests/test_agents_scheduler_failures.py:609`. (The
  `second == first` at `test_scheduler_registrars.py:313` compares
  `{name: id}` dicts of stored jobs, not status dicts — a
  different, still-valid pin. Two other `second == first` hits in
  the suite ARE the same stale class — the group-ritual and
  watch-loop idempotency tests — see Leftovers; they are out of
  scope here.)

### Why a test re-pin, not a production change

Making `ensure_health_drift_job` return the stored job again would
contradict the settled slice-59 contract that ~99 registrar call
sites rely on (they read `status`/`id` from the result) and that
the canonical scheduler itself implements. Production is correct;
the test's expectation is the stale part.

### The re-pin (same strength, not weaker)

```python
assert first["status"] == "created"
assert first["already_scheduled"] is False
assert second["status"] == "unchanged"
assert second["already_scheduled"] is True
for key in ("name", "spec", "kind", "payload", "routine"):
    assert second[key] == first[key]
assert len(sched.jobs) == 1
```

The old assertion implied three things: same job fields, one
stored job, identical status. The first two are kept verbatim; the
third is replaced by the correct status pair
(created → unchanged), which is strictly more informative about
idempotency semantics than whole-dict equality — it asserts the
second call was a no-op, not just that it returned something
equal. The re-pin is non-vacuous: a negative control
(`negative_control.py`, `negative_control.txt`) runs the same
assertion body against a scheduler whose `list_jobs` always
returns `[]` (ensure can never find the existing job, so it
creates on every call) — there the second status is `"created"`
and the stored count is 2, and the re-pinned assertions fail as
they must. No new test was added (the re-pin edits the existing
test), so the "new test must fail on base" rule is met by the
old assertion failing at base plus this negative control; the
re-pinned test file also passes 16/16 against pristine-base
production (`file_newtest_on_baseprod.xml`), proving production
needed no change.

## What changed

| File | Change |
|---|---|
| `tests/test_gapfix_health_drift.py` (`test_ensure_is_idempotent`, ~line 111) | Whole-dict equality replaced by the status-pair + job-field re-pin above (13 lines in, 1 out). No other test touched; the `_Sched` fake, the `ensure` implementation, and every other test in the file are untouched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): total lines 2,261,107 → **2,261,112** (+5 — the re-pin adds 12 lines, 7 of them comments); test functions 53,247, test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice171`. |
| `docs/CAPS_SWEEP_SLICE171.md` | This doc. |

No production file was touched. No `.py` file was added or removed
between regen and commit.

## Before / after

### Touched file — `tests/test_gapfix_health_drift.py` (16 tests)

| | before (base) | after |
|---|---|---|
| collected | 16 | 16 |
| passed / failed / skipped | **15 / 1 / 0** (`file_before.xml`) | **16 / 0 / 0** (`file_after.xml`) |
| failure | `test_ensure_is_idempotent` (line 111, `second == first`) | — none |

The fixed test alone: fails at base
(`idempotent_alone_before.xml`), **passes after**
(`idempotent_alone_after.xml`). The probe before/after shows both
outputs verbatim (see "Probe evidence" above; the probe itself is
unchanged by the fix — it prints the same created/unchanged pair,
which is the correct behaviour).

The neighbouring tests in the same file (register / stale-spec /
None / broken-scheduler / the tick, briefing-provider and tool
tests) all passed before and all pass after; none changed
behaviour. The re-pinned test file run against pristine-base
production also passes 16/16 (`file_newtest_on_baseprod.xml`).

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine-base extraction) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **247 / 1 / 1** (`neighbours_before.xml`, 304 s) | **248 / 0 / 1** (`neighbours_after.xml`, 300 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | same test, same count |

The one before-run failure is NOT a difference in the code under
test — it is a timing flake in the before run itself:
`tests/test_wager_integrity.py::test_group_slots_lifecycle_against_the_estate`
failed only in the full 9-file base run, with the settle message
reading `"slots wager"` instead of `"slots paid 2x on 200"` because
the game finish errored — the stale-transaction watchdog rolled
back an idle transaction held >0.5 s under the shared-cell load
(`StorageError: transaction was rolled back by the stale-transaction
watchdog`). Re-running that single test alone at base passes
(1 passed). The after run is the clean 248/0/1 that slice 170
recorded, so the failure sets are identical modulo that proven
base-run flake; my slice touches no production code and nothing
in the wager path.

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson), not just the worktree
before-run: `git show 18833c35:tests/test_gapfix_health_drift.py`
extracted to scratch and ruffed, vs the worktree file after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_gapfix_health_drift.py` | All checks passed! (`ruff_base.txt`) | All checks passed! (`ruff_after.txt`) |

Identical: zero findings before and after, nothing new on the
changed lines. No other file was touched, so there is nothing else
to compare.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test functions
53,247 → **53,247** (unchanged), test files 2,556 (unchanged),
total files 5,863 (unchanged), total lines 2,261,107 →
**2,261,112** (+5, the re-pin's non-comment lines),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged); files
unchanged otherwise (3,280 `nomorals/` files). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md` (date/branch →
2026-12-18 `feat/games-classes-improve-slice171`) in the same
commit, and `tests/test_stale_numbers.py` passes **7/7** after
regen (`stale_after.txt`). No stale figure remains in either doc
(grep for `slice170`, `2,261,107`, `1,471,796` returns nothing).
No `.py` file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s171/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s171/tmp`.

- Exit code: **0**, single attempt, ~320 s (04:03:27 →
  04:08:47 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 71.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–170. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s171/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the before-runs) from inside the
relevant tree with a `nomorals.__file__` guard asserting the
worktree/extraction copy. No run in this slice resolved to the
editable install's checkout (`~/workspace/nomorals-2.0/nomorals`).
The probe aborts unless the guard holds; the base-extraction runs
guarded the extraction path. (One tooling note: pytest's
`--junitxml=~/...` path resolved under the sacrificial `HOME` in
two runs — the XML files landed under
`fakehome/workspace/cap-sweep-scratch/s171/`; later runs used
absolute `/home/hatch/...` paths. The test results themselves are
unaffected.)

## Leftovers

- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slice 169's and slice 170's leftovers too).
- The neighbours-before run's single timing flake
  (`test_group_slots_lifecycle_against_the_estate`, stale-transaction
  watchdog under full-set load) is documented above; it passes
  alone at base and in the after run. If it recurs, it is a
  load/timing sensitivity in the slots settle path, not a
  regression from this slice (no production code touched).
- Slice 59 fixed four registrar tests with this same identity-shape
  mistake and missed this one — and the full-suite grep for the
  same shape found TWO more live instances of exactly this class
  (same `assert second == first` over an `ensure_job` status dict,
  both verified failing in this worktree, both out of scope for
  this slice — one focus area only — and left for a later slice):
  `tests/test_gapfix_group_rituals.py::test_ensure_ritual_job_idempotent_and_stale_replaced`
  (line 288, `ensure_group_ritual_job`) and
  `tests/test_gapfix_watch_loop.py::test_ensure_is_idempotent`
  (line 118, `ensure_watch_loop_job`). The other `second == first`
  / `assertIs` hits in the suite are different shapes, checked:
  `test_proactive_failures.py:226` compares two `record_contact`
  page objects, and the `assertIs(first, second)` hits
  (`test_gapfix_scfix_service.py`, `test_os_core.py`,
  `test_r10_startup_shutdown.py`, `test_voice_lifecycle.py`) are
  cached/singleton returns, not ensure status dicts.
