# CAPS SWEEP — Slice 104: slice-99 leftover, `test_shift_job_idempotent_and_stale_replaced`

Base: `6080e696` (slice 103 head). Branch: `feat/games-classes-improve-slice104`.
Worktree: `~/workspace/nomorals-2.0-gc-s104`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = 6080e696).
Scratch/probes: `~/workspace/cap-sweep-scratch/s104/`.

## The leftover (slice 99)

> "`test_shift_job_idempotent_and_stale_replaced`
> (`tests/test_agency_adapters_proactive.py:988`) — `ensure_job`
> returns a fresh `{'already_scheduled': True}` dict instead of the
> stored job object, so `job1 is job2` fails."

## Diagnosis: the recorded cause is exactly right, and the slice-59 contract covers this test

Read the full test first (it sits at line 1021 in this checkout, not
988 — the file grew since slice 99 recorded the line):

```python
def test_shift_job_idempotent_and_stale_replaced():
    sched = FakeScheduler()
    job1 = ensure_agency_shift_job(sched)
    job2 = ensure_agency_shift_job(sched)
    assert job1 is job2 and len(sched.jobs) == 1
    job3 = ensure_agency_shift_job(sched, spec="0 * * * *")
    assert job3 is not job1 and len(sched.jobs) == 1
    assert job3["spec"] == "0 * * * *"
```

Which `ensure_job` does it exercise? `ensure_agency_shift_job`
(`nomorals/agency/wiring.py:71`) is a thin delegate to the **shared**
`ensure_job` (`nomorals/scheduler/ensure.py`) on a duck-typed
`FakeScheduler` defined in the same test file (`list_jobs` /
`add` / `remove`, no `ensure_job`, no `update_job`, no
`set_interval`). So this is the shared duck path — the very path the
slice-59 contract pins, and the path slice 66 made copy-on-every-path:

- Slice 59's contract note in `ensure_job`'s docstring: "this returns
  a status *dict*, not the stored job object — identity across calls
  is not promised. The canonical scheduler builds a fresh dict on
  every return path and this duck path returns a copy on every path
  too (slice 66…), so callers must compare by ``id``/``status``,
  never by ``is``."
- Pinned by `tests/test_scheduler_registrars.py`:
  `test_ensure_job_contract_is_equality_not_identity` (slice 59) and
  `test_duck_ensure_job_unchanged_returns_copy_not_stored_row`
  (slice 66). Both pass untouched on this base.

Reproduced on the pristine base (log `logs/target_base.log`):
`AssertionError: assert ({'already_scheduled': False, 'id': 'j1',
…} is {'already_scheduled': True, 'id': 'j1', …})` — the two dicts
carry the same id `j1` and differ only in the status stamp, exactly
the contract shape. No evidence contradicts the slice-59 contract,
so no production change and no contract re-decision: this is the
sixth registrar test with the stale identity assumption (slice 59
fixed quiz, share, burn-note, flight-track; slice 61 fixed the
unified-scheduler one; this one lives in the agency file the slice-59
sweep did not reach).

The "stale replaced" half had never run on base — the test died at
the `assertIs` line first. A probe
(`probe_shift_tail.py`, log `logs/probe_tail_base.log`) exercised it
directly on the pristine base and it is genuinely correct behaviour,
not a hidden defect:

| Check (pristine base) | Result |
|---|---|
| `job1["id"] == job2["id"]` (`j1`), `created` → `unchanged` | PASS |
| `already_scheduled` `False` → `True`, one stored job | PASS |
| `job3` id `j2` != `j1`, `status == "updated"`, `changed == ["spec"]` | PASS |
| one stored job after replace, and it IS the new spec (`j2`, `0 * * * *`) | PASS |

The old tail assertions were weak, though: `job3 is not job1` is
trivially true for any two fresh dicts, and nothing checked that the
stale row was actually gone rather than left alongside the new one.
So the re-pin strengthens the tail too (see below).

## Fix: test-side only, slice 59/61 pattern

`tests/test_agency_adapters_proactive.py` —
`test_shift_job_idempotent_and_stale_replaced` only:

- `assert job1 is job2` → id equality + `job1["status"] ==
  "created"` + `job2["status"] == "unchanged"` +
  `job2["already_scheduled"] is True` + one stored job, with the
  contract comment.
- `assert job3 is not job1` → the strictly stronger
  `job3["id"] != job1["id"]` + `job3["status"] == "updated"`, plus
  two new assertions the old test never made: the single stored row
  is the replacement (`sched.jobs[0]["id"] == job3["id"]`,
  `sched.jobs[0]["spec"] == "0 * * * *"`).

No production file touched. No shared helper/fixture changed — the
defect was the assertion, not the `FakeScheduler` (it assigns fresh
sequence ids on `add`, so the remove+add replacement already models
the real contract, unlike the slice-59 flight fake).

Honest note on the fail-on-base question: the OLD test fails on base
and the NEW test passes on base too — verified in a clean-checkout
worktree at `6080e696` with only the new test file copied in
(log `logs/target_new_on_pristine.log`, exit 0). That is the expected
shape for a test-side contract re-pin: the new version pins
already-correct behaviour, so it cannot fail on base; the proof it
catches the defect is the old version failing there. The probe above
is the independent evidence the behaviour was correct before the
edit.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest … -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s104/tmp`,
`PYTHONPATH=<worktree>` (verified `nomorals.__file__` is the worktree
copy before trusting any result). Counts from `--junitxml`.

| Run | Collected | Baseline (6080e696) | After fix |
|---|---|---|---|
| Target test alone | 1 | **1 failed** (`job1 is job2`) | **1 passed, exit 0** |
| Affected file `test_agency_adapters_proactive.py` (reverse order) | 49 | — | **49 passed, exit 0** |
| Affected + neighbours (`test_agency_authority.py`, `test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`, `test_layering.py`) | 134 | **128 passed / 6 failed** | **129 passed / 5 failed** |

Failure-name diff (before → after): exactly one name drops —
`tests.test_agency_adapters_proactive::test_shift_job_idempotent_and_stale_replaced`;
**zero new failures**. The 5 remaining failures are the untouched
leftovers (see below).

Per-file after: proactive 49/49, agency_authority 19/19,
batchb_registry_identity 11/11, fix17 44/47, layering 6/8.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s104/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s104/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s104/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log; ~4.1 min wall)
```

Honest result: **exit 0**. The only 8 ✗ are the same
"not provisioned on this machine yet — provisions on demand" engines
as slices 59–66 (php-web, temurin-jdk, ghidra-headless, unblob,
binwalk, tshark, frida, gdb). The log carries the expected
isolated-home warning that no LLM provider is configured, so Devon
runs on the scripted mock provider there. **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**
This slice touches one test file only; nothing `doctor` loads is
affected by it either way.

## Ruff

`ruff check tests/test_agency_adapters_proactive.py`: **8 errors
before, 8 errors after — identical, all pre-existing** (import-block
sorting and the like at the top of the file; none in the changed
lines). No new lint introduced.

## Files changed

- `tests/test_agency_adapters_proactive.py` —
  `test_shift_job_idempotent_and_stale_replaced` re-pinned to the
  slice-59 contract (id/status equality; stale-replacement tail
  strengthened with the stored-row check).
- `docs/CAPS_SWEEP_SLICE104.md` — this file.

## Leftovers (untouched, out of scope for this slice)

1. `tests/test_fix17_weaknesses.py::test_3_settings_carry_location_defaults`
   — Lagos default. Still failing on base and after.
2. `tests/test_fix17_weaknesses.py::test_9_boomplay_search_live`
   — live site. Still failing on base and after.
3. `tests/test_fix17_weaknesses.py::test_16_layering_green` and
   `tests/test_layering.py::TestLayering::test_no_upward_imports`
   (81 upward-import violations) /
   `test_dynamic_imports_are_frozen` (6 dynamic imports) — slice 103
   leftovers. Still failing on base and after.
4. `tests/test_world_prosperity.py` coin-regex mismatch — not run
   here, untouched.
5. Live verification still owed on the user's box (unchanged from
   prior slices): nothing here needed a live Telegram tap, but the
   agency-shift job's real registration on boot (idempotent
   re-registration across restarts, stale-spec replacement on a real
   scheduler) should be eyeballed there once.
