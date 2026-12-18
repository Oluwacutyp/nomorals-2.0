# Caps sweep — slice 153: the standalone restart test with no `play_download_jobs` row

## What this slice did

Slice 152 recorded `test_restart_mid_download_is_reported_once_not_silently_lost`
(in `tests/test_downloads_pass53.py:691` — slice 152's doc says `:660`,
the same assertion before its fixture added 31 lines) as the one
leftover in its touched-file verification: failing alone at base in
clean and real homes, `rows == []` in `play_download_jobs`. This slice
closes it, diagnosed with evidence before any edit:

- **Production is not wrong.** `_play_download_bg` submits the job
  and calls `_play_dl_record_start`, which inserts the `running` row
  — against the real `Database` surface. The probe proves the full
  lifecycle (submit → row → restart harvest → exactly-once report)
  works once the store answers the calls production makes.
- **The test's fake DB was wrong — by omission.** The test's
  `_SqliteDb` ("The storage Database surface (execute/query/
  query_one)") never implemented `table_info()`, which production's
  `_play_dl_db()` calls to guard the requester-column ALTER
  (`runtime_media.py:4256`). The missing method raised
  `AttributeError` inside `_play_dl_db()`'s broad `except`, which
  swallowed it (`record_failure` + return `None`), so
  `_play_dl_record_start` returned early and the INSERT never ran —
  and the harvester, which also goes through `_play_dl_db()`, never
  saw the loss either. The table existed (the CREATE ran first) and
  was empty: the job was never recorded at start, so the restart
  had nothing to report.
- **The fix is test-side, one method on the fake.** `_SqliteDb`
  gains `table_info`, mirroring `nomorals.storage.db.Database.
  table_info` exactly (`PRAGMA table_info("name")` via `query`,
  a list of `{"name": ...}` dicts). No production code changed, no
  assertion changed, no new test added — the existing test already
  covers the restart-report contract end to end; it failed only
  because its simulated store did not implement the surface
  production uses.

Worktree `~/workspace/nomorals-2.0-gc-s153`, base `119bb895` (slice
152 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe — the venv's editable install points
at `~/workspace/nomorals-2.0`, so every run sets
`PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s153/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE152.md` (the failure as recorded)
   and `docs/CAPS_SWEEP_SLICE151.md` (the durable-store isolation
   pattern), the test (`tests/test_downloads_pass53.py:655-711`),
   the production record path (`nomorals/agents/partner/
   runtime_media.py`: `_play_download_bg` at `:3696` (calls
   `_play_dl_record_start` at `:4103`), `_play_dl_db` at `:4218`,
   `_play_dl_record_start` at `:4264`, `_harvest_play_downloads`
   at `:4414`), and the real store
   (`nomorals/storage/db.py:1838`, `Database.table_info`).
2. Reproduced the failure alone at base in clean and real homes,
   then probed the mechanism with a minimal lifecycle probe
   (`probe_restart.py`): `_play_dl_db()` on the fake, the table
   state, `db.table_info` on the fake, the real `Database`
   surface, and a full submit → row check.
3. Fixed with the one missing method on the fake, then re-ran
   everything (target alone clean + real, its file, the probe, the
   9-file neighbour set, the census gate, ruff, doctor).
4. The fix adds 11 non-blank non-comment lines, so the census
   moved by exactly that — regenerated with the documented
   one-step `~/workspace/cap-sweep-scratch/s142/regen_census.py`
   and updated README/SUITE_RUNTIME in the same commit; no `.py`
   file was added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failure at base

```
rows = db.query("SELECT * FROM play_download_jobs WHERE job_id = ?",
                (job_id,))
assert rows and rows[0]["status"] == "running", rows
AssertionError: []
tests/test_downloads_pass53.py:691: AssertionError
```

The row is missing entirely — not a wrong status, not a wrong key:
the table exists and is empty.

### The probe table

| Probe | Result |
|---|---|
| Restart alone, real home (base) | **FAIL** at `:691`, `rows == []` (`restart_alone_real_home.txt`) |
| Restart alone, clean `NM_HOME` (base) | **FAIL** at `:691`, identical (`restart_alone_clean_home.txt`) |
| Full file, real home (base) | 21 tests: 20 passed / **1 failed** — restart only (`file_before.txt`) |
| `_play_dl_db()` on the fake (probe, base) | **`None`** — and `_play_dl_table_submitted` never set (`probe_base.txt`) |
| Table state after `_play_dl_db()` (probe, base) | table **exists**, rows `[]` — the CREATE ran, then something after it failed |
| `db.table_info(...)` on the fake (probe, base) | **`AttributeError: '_SqliteDb' object has no attribute 'table_info'`** |
| Real `Database` surface | **`table_info` exists** (`nomorals/storage/db.py:1838`) |
| Full lifecycle on the fake (probe, base) | job submitted fine (`ack == ""`, real job id), rows for the job `[]` |
| Same probe after the fix | `_play_dl_db()` returns the db, `table_info` lists all 7 columns **including `requester`** (the ALTER landed), the submitted job's row is present with `status == "running"` and a boot id (`probe_after.txt`) |
| Restart alone, real home (after fix) | **PASS** (`restart_alone_real_home_after.txt`) |
| Restart alone, clean `NM_HOME` (after fix) | **PASS** (`restart_alone_clean_home_after.txt`) |
| Full file, real home (after fix) | 21 tests: **21 passed / 0 failed** (`file_after.txt`) |

### What the test asserts, what production does, and why there is no row

- **The test asserts** (F9: a restart mid-download is reported,
  once): submit a download that parks on an event, read its row
  from `play_download_jobs` (`status == "running"`), then boot a
  fresh runtime against the same DB, harvest, and expect exactly
  one "restart" notice naming the song — and no repeat on a second
  harvest.
- **Production does** exactly that — when the store implements the
  surface it uses. `_play_download_bg` submits the job, then
  `_play_dl_record_start` inserts the row; the harvester reads
  still-`running` rows under a different boot id and reports each
  once, marking it `lost-reported`. The after-fix probe shows the
  row landing with the right status and boot id, and the test
  passing in both homes proves the harvest half too.
- **Why there is no row:** the chain breaks at the first store
  call after the CREATE. `_play_dl_db()` runs the CREATE, then
  reads the live columns via `db.table_info("play_download_jobs")`
  to decide whether the pre-requester store needs its guarded
  ALTER. The test's `_SqliteDb` has no such method, so the call
  raises `AttributeError`; `_play_dl_db()`'s broad `except`
  records the failure and returns `None`; `_play_dl_record_start`
  sees `db is None` and returns without inserting. The same
  `None` also blanks the harvester's restart-loss section on the
  fresh runtime, so the loss would have been invisible from both
  ends. The job itself was fine — the probe shows a real job id
  and `ack == ""` at base — only the durable record never landed.
- **Why this is the fake, not production:** `table_info` is part
  of the real `Database` surface (`nomorals/storage/db.py:1838`,
  `return self.query(f'PRAGMA table_info("{name}")')`), and
  `_play_dl_db()`'s use of it is the documented lease-token
  precedent for guarded ALTERs on pre-existing stores. The fake's
  own docstring claimed to be "the storage Database surface" while
  implementing only three of its methods; the fourth is the one
  production added when the `requester` column arrived. The
  swallow in `_play_dl_db` is by design (fire-and-forget DDL on
  the submit path, `record_failure` for visibility) — it is what
  turned a missing fake method into a silent empty table instead
  of a loud error, but the missing method is the cause.

### Which side was wrong, and why

The test's fake store was wrong, on two independent pieces of
evidence:

- **Production works against the real surface.** The real
  `Database` has `table_info`; the after-fix probe shows the row,
  the ALTER, and the harvest all behaving as the F9 contract
  describes, with no production change at all.
- **The failure is exactly the missing method, nothing else.**
  The probe isolates it: `_play_dl_db()` returns `None` on the
  fake and the db on the same code path once `table_info` exists;
  the table exists but is empty at base (CREATE ran, INSERT never
  did); the job submits fine. No other method is missing — the
  full test passes with only this one added.

The fix therefore completes the fake's surface, not production
and not the test's assertions.

### Why this shape, and not the alternatives

- **One method on the fake, mirroring the real implementation
  verbatim.** `PRAGMA table_info("name")` through the fake's own
  `query`, so the returned rows have the same `{"name": ...}`
  shape production reads. A hand-rolled column list would have
  re-implemented the store's answer and could drift from it.
- **Not a production change.** Making `_play_dl_db()` tolerate a
  missing `table_info` (e.g. assuming the column exists) would
  trade a real guard — the ALTER that keeps pre-requester stores
  readable — for a test-double gap, and would hide the same
  missing-method failure in any other fake. The guard stays
  exactly as designed.
- **Not a different fake store.** Swapping `_SqliteDb` for the
  real `Database` would drag the full migration/schema machinery
  into a test whose point is two "processes" sharing one
  in-memory store; the fake's shape is right, it was just one
  method short.
- **No new test added.** The existing test already covers the
  restart-report contract end to end (record → restart → report
  once → no repeat); it failed only for want of a complete fake,
  so no pin test earns its place. The lifecycle probe in scratch
  (`probe_restart.py`, base vs after) is the evidence, not a new
  test.

## Before / after

### Target test

| | before (base `119bb895`) | after |
|---|---|---|
| `test_restart_mid_download_is_reported_once_not_silently_lost` alone, real home | **FAIL** — `:691`, `rows == []` | **PASS** |
| `test_restart_mid_download_is_reported_once_not_silently_lost` alone, clean `NM_HOME` | **FAIL** — `:691`, identical | **PASS** |

### Its file (`tests/test_downloads_pass53.py`, 21 tests)

| | before | after |
|---|---|---|
| real home | 20 passed / **1 failed** / 0 skipped — restart only | **21 passed / 0 failed** / 0 skipped |

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–152 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. (Before run 201 s, after run 181 s.)

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **1 failed** — the fix adds 11 lines, the pinned count was stale (`stale_numbers_before_regen.txt`) | **7 passed** after the one-step regen (`stale_numbers_after.txt`) |

Only the total-line count moved (2,259,207 → 2,259,218: the
fake's new method plus its docstring note — 15 insertions / 2
deletions in the diff, 11 of them non-blank non-comment lines).
Test functions, test files, total files, `nomorals/` lines all
unchanged. README.md ("What's built" line, "Honest status"
paragraph, Development comment) and `docs/SUITE_RUNTIME.md`
("Current measured shape") updated in the same commit; branch
strings moved to `feat/games-classes-improve-slice153`. No `.py`
file was added or removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| `tests/test_downloads_pass53.py` | 5 errors | **5 errors** |

The 5 after-errors are the identical pre-existing findings, only
shifted +13 lines (`F401` unused `subprocess`, `E402` mid-file
import, `SIM117`, `B905`, function-level `I001`). No new finding
on any line this slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s153/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s153/tmp`.

- Exit code: **0**, single attempt, 237 s (~3.9 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 77.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; frida/gdb not
  provisioned on this machine (provision on demand).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s153/baselines/doctor.log`.

## Leftovers

- None from this slice: the restart test was the last failing test
  in `test_downloads_pass53.py`, and the file is now 21/21 green.
- The 4 pre-existing failures in the shared-state files slice 152
  recorded (`test_downloader`, `test_downloader_failures`,
  `test_d17p3_proxy_adoption`, `test_d17p4_acceptance`) were not
  re-run here — this slice touches none of their code paths and
  its neighbour set is unchanged; they remain slice 152's
  leftovers, not this slice's scope.
- The `_play_dl_db()` swallow itself (broad `except` → `None`)
  is by design, but it is what made a missing fake method surface
  as an empty table instead of a loud error. If a future fake
  drops another `Database` surface method, the same silence will
  recur; a louder `record_failure` already exists, so this is a
  note, not a defect.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s153/`: `baselines/` (restart
alone clean/real before+after, full-file before+after, neighbours
before+after XML + logs, ruff before+after, census regen output,
stale-numbers before/after, doctor log), `probe_restart.py` +
`probe_base.txt` / `probe_after.txt` (the lifecycle probe),
`clean_home/` (isolated-home probe), `neigh_home_before/` /
`neigh_home_after/` (neighbour-run homes), `nm_home/` (doctor
home), `tmp/` (pytest TMPDIR), `base-wt/` (`git archive`
extraction of base `119bb895` for the before-runs). Nothing in
scratch is committed.
