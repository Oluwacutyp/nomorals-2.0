# Caps sweep — slice 145: slice-136 leftover, `test_ensure_offline_sync_job_registers`

## What this slice did

Slice 136's own-test set (`test_hardware_mesh_standalone.py` +
`test_gapfix_offline_host.py`, 40 tests) ran 39/1, the one failure
`test_ensure_offline_sync_job_registers` — pre-existing at base,
proven alone at base, an identity assertion on scheduler
re-registration, unrelated to layering. This slice closes it.

The diagnosis, proven with a probe before any edit: **the test was
wrong, production was right.** `ensure_offline_sync_job` is a thin
delegate to the shared `ensure_job` seam, whose slice-59 contract
is equality/status-only — it returns a fresh status dict on every
path, never the stored job object — so `assert ... is job` asserts
something the contract never promised. The test is re-pinned to
that contract in the slice-104 shape, and its tail is strengthened
to cover the stale-spec replacement the old test never exercised
(which exposed a second, fake-side defect: the `FakeScheduler`
reused ids after a remove+add, fixed in the slice-59 flight-fake
shape).

No production code touched, no new test added (same test function,
strengthened — the test count stays 53,220), no other pin/test
touched. The target test now passes and every neighbour set is
identical before/after.

Worktree `~/workspace/nomorals-2.0-gc-s145`, base `dcba5eab`
(slice 144 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s145/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE136.md` (the failure as recorded),
   `docs/CAPS_SWEEP_SLICE59.md` and `docs/CAPS_SWEEP_SLICE104.md`
   (the `ensure_job` contract and the last identity-test re-pin),
   the test (`tests/test_gapfix_offline_host.py:399`), the
   registrar (`nomorals/agents/offline_host.py:364`,
   `ensure_offline_sync_job`) and the shared seam
   (`nomorals/scheduler/ensure.py`, `ensure_job`) before deciding
   anything.
2. Reproduced the failure alone at base and ran a minimal probe of
   `ensure_job` re-registration (register twice, compare
   identity/equality/status/stored rows, plus a stale-spec leg)
   against the worktree copy — the probe, not the failure text, is
   the evidence for the decision below.
3. Re-pinned the test to the contract, strengthened its tail, fixed
   the fake's id reuse, and re-ran everything (target alone, own
   files, the slice-59/104 registrar files, the 9-file neighbour
   set, the census files, ruff, doctor).

## Diagnosis, with probe evidence

The test, at base (`tests/test_gapfix_offline_host.py:399-415`):

```python
scheduler = FakeScheduler()
job = ensure_offline_sync_job(scheduler)
assert job is not None
assert job["name"] == OFFLINE_SYNC_JOB
assert job["spec"] == "every 5m"
assert job["payload"]["tool"] == OFFLINE_SYNC_TOOL
assert job["routine"] is True
# Idempotent: a second registration returns the same job.
assert ensure_offline_sync_job(scheduler) is job
assert len(scheduler.jobs) == 1
```

Which `ensure_job` does it exercise? `ensure_offline_sync_job`
(`nomorals/agents/offline_host.py:364-382`) is a thin delegate to
the **shared** `ensure_job` (`nomorals/scheduler/ensure.py`) on a
duck-typed `FakeScheduler` defined in the same test file
(`list_jobs` / `add` / `remove`, no `ensure_job`, no `update_job`,
no `set_interval`). So this is the shared duck path — the very path
the slice-59 contract pins, and the path slice 66 made
copy-on-every-path:

- Slice 59's contract note in `ensure_job`'s docstring: "this
  returns a status *dict*, not the stored job object — identity
  across calls is not promised. The canonical scheduler builds a
  fresh dict on every return path and this duck path returns a copy
  on every path too (slice 66…), so callers must compare by
  ``id``/``status``, never by ``is``."
- Pinned by `tests/test_scheduler_registrars.py`:
  `test_ensure_job_contract_is_equality_not_identity` (slice 59)
  and `test_duck_ensure_job_unchanged_returns_copy_not_stored_row`
  (slice 66). Both pass untouched on this base (see the registrar
  set below: 335/335).

The baseline failure, reproduced alone (`target_before.txt`):

```
tests/test_gapfix_offline_host.py:414: AssertionError
assert {'already_scheduled': True, 'id': 'job-1', ...} is
       {'already_scheduled': False, 'id': 'job-1', ...}
```

Both dicts carry the same id `job-1` and differ only in the status
stamp — exactly the contract shape, exactly the slice-104 failure
shape.

The probe (`probe_rereg.py`, log `probe_base.txt`, run at base
against the worktree copy) registers twice on the test's own
`FakeScheduler` shape and records what production actually does:

| Check (pristine base) | Result |
|---|---|
| `job1 is job2` | `False` — the only thing the test asserted |
| `job1["id"] == job2["id"]` (`job-1`) | `True` |
| statuses `created` → `unchanged` | correct |
| `already_scheduled` `False` → `True` | correct |
| stored rows after both calls | exactly 1 |
| `job1 is stored row` / `job2 is stored row` | `False` / `False` — both are copies, per slice 66 |
| stored row polluted with `status`/`already_scheduled` | `False` — keys are only `id/kind/name/payload/routine/spec` |
| first-call fields (`name`/`spec`/`payload.tool`/`routine`) | all correct |

No evidence contradicts the slice-59 contract, so no production
change and no contract re-decision: this is the seventh registrar
test with the stale identity assumption (slice 59 fixed quiz,
share, burn-note, flight-track; slice 61 the unified-scheduler
one; slice 104 the agency-shift one; this one lives in the offline
file the slice-59 sweep did not reach). The deadthings challenge
test (`test_deadthings_games.py:1118`) is the known exception that
proves the rule — that registrar deliberately re-fetches the live
row and returns it, so its identity is its own promise, not
`ensure_job`'s; `ensure_offline_sync_job` has no such re-fetch,
it returns `ensure_job`'s status dict directly.

### The stale-spec tail had never run — and the fake hid a defect

The old test had no stale-spec leg at all, so the registrar's own
docstring promise ("replaced when its spec goes stale") was
untested. The probe exercised it directly on the pristine base:

| Check (pristine base, `spec="every 10m"`) | Result |
|---|---|
| `job3["status"] == "updated"`, `changed == ["spec"]` | correct |
| one stored row after replace, and it IS the new spec (`every 10m`) | correct |
| `job3["id"] != job1["id"]` | **`False`** — both `job-1` |

Production is correct here too — the remove+add replacement lands
the new spec in the single stored row — but the fake's `add`
assigned ids from `len(self.jobs) + 1`, so after the removal
(`len == 0`) the replacement reused `job-1`. A tail asserting id
inequality would fail on the fake, not on production. That is the
slice-59 flight-fake defect in miniature, and it is fixed the same
way: the fake now assigns fresh sequence ids (`self._seq += 1`).
The fake is used only by this test in this file (verified by grep:
its only use is line 406), so the fix is contained to this seam.

## Decision: test-side only, slice-104 shape

`tests/test_gapfix_offline_host.py` only — the target test plus
its `FakeScheduler`:

- `assert ensure_offline_sync_job(scheduler) is job` → id equality
  + `job["status"] == "created"` + `second["status"] ==
  "unchanged"` + `second["already_scheduled"] is True` +
  name/spec equality + one stored job, with the contract comment
  citing slice 59. The first-call assertions (`name`/`spec`/
  `payload.tool`/`routine`) are kept, plus the new
  `job["already_scheduled"] is False` from the probe.
- The status stamp must not leak into storage: `assert "status"
  not in scheduler.jobs[0]` and the same for
  `already_scheduled` — the slice-66 behaviour the probe proved.
- The stale-spec tail is strengthened in the slice-104 shape:
  `third["id"] != job["id"]` (strictly stronger than the old
  test's never-written `is not`) + `third["status"] == "updated"`
  + `third["changed"] == ["spec"]`, plus the stored-row check the
  old test never made (`sched.jobs[0]["id"] == third["id"]`,
  `sched.jobs[0]["spec"] == "every 10m"`, still exactly 1 row).
- `FakeScheduler.add` now assigns fresh sequence ids instead of
  `len(self.jobs) + 1` (slice-59 flight-fake shape), with the
  comment explaining why; the first id is still `job-1`.

No production file touched. No shared helper/fixture changed. No
new test function added — the same test, re-pinned and
strengthened, so the test count is unchanged and no census
re-derivation is needed for the count itself (the +20 net lines
the edit adds do move the line census — see Census below).

Honest note on the fail-on-base question: the OLD test fails on
base and the NEW test passes on base too — verified in a pristine
base extraction (`git archive dcba5eab` into
`~/workspace/cap-sweep-scratch/s145/base-extract`, the modified
test file copied in with no other change;
`target_new_on_base.txt`, exit 0). That is the expected shape for
a test-side contract re-pin (slice 104 said the same): the new
version pins already-correct behaviour, so it cannot fail on base;
the proof it catches the defect is the old version failing there
(`target_before.txt`), and the probe above is the independent
evidence the behaviour was correct before the edit.

## What changed

| File | Change |
|---|---|
| `tests/test_gapfix_offline_host.py` | `test_ensure_offline_sync_job_registers` re-pinned to the slice-59 contract (id/status equality; no `is`); stale-spec replacement tail added (slice-104 shape); stored-row no-status-leak assertions; `FakeScheduler.add` assigns fresh sequence ids instead of `len()`-based ids. No test added or removed. |
| `README.md`, `docs/SUITE_RUNTIME.md` | Census re-derived (the edit adds a net +20 non-blank non-comment lines: 2,258,820 → **2,258,840**; test functions stay 53,220 — no test added or removed). |
| `docs/CAPS_SWEEP_SLICE145.md` | This doc. |

## Before / after

### Target test alone

| | before (base `dcba5eab`) | after |
|---|---|---|
| `test_ensure_offline_sync_job_registers` | **FAIL** (`test_gapfix_offline_host.py:414`, `is` assertion, both dicts id `job-1`) | **PASS** |
| elapsed | 4.2 s pytest | **3.4 s pytest** |

### Own test files (2 files)

`test_gapfix_offline_host.py` (the offline host: queue/drain/
tick/applier) and `test_hardware_mesh_standalone.py` (the offline
tool: status / matrix / queue) — slice 136's own-test set.

| | before | after |
|---|---|---|
| collected | 40 | 40 |
| passed / failed / skipped | **39 / 1 / 0** | **40 / 0 / 0** |
| failure | `test_ensure_offline_sync_job_registers` | none |
| elapsed | 287 s pytest (first-run cold imports) | **17 s pytest** |

The single failure is the target test; the other 39 results are
identical. (The before-run's 287 s vs 17 s after is first-run
cold-import cost on this box, not a change in the tests — the
after-run re-ran the same 40 tests in 17 s.)

### Scheduler `ensure_job` files (8 files, slice 59/104 set)

`test_scheduler_registrars.py`, `test_group_games.py`,
`test_gapfix_share.py`, `test_memory_burn_notes.py`,
`test_travel_tracking.py`, `test_agency_adapters_proactive.py`,
`test_games_organs_wiring.py`, `test_deadthings_games.py`.

| | before | after |
|---|---|---|
| collected | 335 | 335 |
| passed / failed / skipped | **335 / 0 / 0** | **335 / 0 / 0 — identical** |
| elapsed | 213 s pytest | **185 s pytest** |

The contract-pinning tests (`test_ensure_job_contract_is_equality_not_identity`,
`test_duck_ensure_job_unchanged_returns_copy_not_stored_row`,
the slice-104 shift test) pass untouched on both sides, as they
must: this slice re-pins a test to their contract, it does not
re-decide it.

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical verdicts** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 281 s pytest | **276 s pytest** |

### Census (the +20 lines, not a new test)

No test was added or removed — the test count is unchanged at
53,220. The re-pin edits themselves add a net +20 non-blank,
non-comment lines (22 added / 2 removed, counted from the diff),
so `test_stale_numbers.py` failed once after the edits
(`'2,258,840 non-blank' not found`, 6/1 — `stale_after.txt`)
exactly as designed. Regenerated with slice 142's one-step
command (`regen_census.py`, `regen_after.txt`): test functions
53,220, test files 2,555, total files 5,862, total lines
2,258,820 → **2,258,840**, `nomorals/` files 3,280 / lines
1,471,444 — all else unchanged. Pasted into README.md (3 spots)
and `docs/SUITE_RUNTIME.md` (date/branch line + 1 spot); no stale
figure remains in either doc (grep for `2,258,820` / `slice144`
returns nothing). No `.py` file was added/removed between running
the regeneration and committing (the only file added after it is
this `.md` doc, which the census does not count).

`tests/test_stale_numbers.py` + `tests/test_audit_fix_docs.py`
(22 tests combined): **22 / 0 after** (`stale_after2.txt` /
`.xml`, 31 s, exit 0).

### Ruff on touched files

- Before: **0 errors** (`ruff_before.txt`).
- After: **0 errors — identical** (`ruff_after.txt`). No new
  ruff error was introduced.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s145/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s145/tmp`.

- Exit code: **0**, ~324 s wall for the command (~5.4 min),
  captured directly from the foreground run, first attempt (no
  restart kill).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–144.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s145/doctor.log`.

## Leftovers

- Slice 136's leftover is closed: its own-test set is now 40/40.
  The remaining layering debt from slice 136 is untouched by this
  slice — `test_no_upward_imports` still carries the 7 class-(b)
  grandfathered violations (2 singletons + 5 `cognition/surfaces.py`
  boot-wiring items) and `test_dynamic_imports_are_frozen` still
  carries the same 6 dynamic imports; the layering file itself was
  not touched here.
- The slice-59 leftover 2 stands: the duck-path unchanged branch
  still writes status fields into the scheduler's stored row in the
  pre-slice-66 sense only in the sense that the copy is what is
  returned — slice 66 already fixed the leak this test now pins
  (`"status" not in scheduler.jobs[0]`). No further follow-up
  identified here.
- Live verification still owed on the user's box (unchanged from
  prior slices): the offline sync job's real registration on boot
  (idempotent re-registration across restarts, stale-spec
  replacement on a real scheduler) should be eyeballed there once.
- `test_stale_numbers.py` will go stale again by construction on
  the next slice that moves a count; the one-step regeneration is
  `~/workspace/cap-sweep-scratch/s142/regen_census.py` (see slice
  142's doc).

## Files changed

- `tests/test_gapfix_offline_host.py` — target test re-pinned to
  the slice-59 contract, stale-spec tail added, stored-row
  no-leak assertions, `FakeScheduler.add` sequence ids.
- `README.md` — census re-derived (3 spots: 2,258,820 →
  2,258,840, branch slice144 → slice145).
- `docs/SUITE_RUNTIME.md` — census re-derived (date/branch line +
  1 spot).
- `docs/CAPS_SWEEP_SLICE145.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s145/` —
  `probe_rereg.py` / `probe_base.txt` (re-registration probe:
  same id, `created` → `unchanged`, 1 stored row, both returns
  copies, no status leak; stale leg `updated`/`["spec"]`/1 row,
  id reused `job-1` on the old fake),
  `target_before.txt` / `.xml` (1 failed, line 414) /
  `target_after.txt` / `.xml` (1 passed) /
  `target_new_on_base.txt` / `.xml` (new test passes on pristine
  base extraction),
  `own_before.txt` / `.xml` (40: 39/1) /
  `own_after.txt` / `.xml` (40: 40/0),
  `registrars_before.txt` / `.xml` (335: 335/0) /
  `registrars_after.txt` / `.xml` (335: 335/0),
  `neighbours_before.txt` / `.xml` (249: 249/0/1) /
  `neighbours_after.txt` / `.xml` (249: 249/0/1),
  `stale_after.txt` (7: 6/1, the +20-line drift) /
  `stale_after2.txt` / `.xml` (22: 22/0),
  `ruff_before.txt` / `ruff_after.txt` (0 errors, identical),
  `regen_after.txt` (census 53,220 / 2,258,840),
  `base-extract/` (pristine-base `git archive dcba5eab`
  extraction used for the new-test-on-base check),
  `doctor.log` (exit 0, ~324 s, first attempt), `nm_home/`
  (fresh doctor home), `tmp/` (`TMPDIR`).
