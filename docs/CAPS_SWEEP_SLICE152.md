# Caps sweep — slice 152: the order-dependent `test_orchestrator_rejects_phantom_success_path`

## What this slice did

Slice 148 recorded `test_orchestrator_rejects_phantom_success_path`
(in `tests/test_downloads_pass53.py:287`) as the one delta in its
touched-file verification, proven **failing alone at pristine base**
(same line-307 assertion: the report carries no `"direct"` stage),
and slices 149/150/151 listed it as pre-existing and untouched. This
slice closes it, diagnosed with evidence before any edit:

- **Production is not wrong.** `MediaDownloader.download()` refuses
  a URL the durable download-failure memory condemns, with a
  `"guard"` stage, before any stage fetches it again — the
  documented dead-link bound (owner report 2026-11-17, the engine
  as choke point). The phantom test's fixture URL
  `https://x.test/a.mp3` was condemned by a live `no_media` record,
  so the guard fired and the direct stage never ran.
- **The test was wrong — by omission, and it poisons itself.** The
  phantom test's own clean run WRITES the record that refuses its
  next run: its direct stage rejects the ghost path as
  `no_media_found`, and `download()` records `no_media` for the URL
  (6 h TTL, persistent kind). The sibling
  `test_orchestrator_reports_disk_truth_not_claimed_bytes` reuses
  the same URL, so in one process the phantom test poisons it too.
  Neither test redirected the memory's home.
- **The fix is test-side isolation, in the repo's own established
  pattern.** `tests/test_downloads_pass53.py` gains the same autouse
  fixture `tests/test_downloader.py` and
  `tests/test_play_audit_fixes.py` (slice 151) already use: each
  test gets its own `NM_HOME` and a cleared failure memory before
  and after. One necessary deviation from the pattern: the home
  lives OUTSIDE the test's `tmp_path` (via `tmp_path_factory`),
  because this file passes `tmp_path` itself as the download target
  dir and the python-API freshness scan is recursive — a home under
  `tmp_path` puts the `NM_HOME` database files the download call
  opens (`home/data/nomorals.db*`) inside the scan, and the largest
  (the multi-MB wal) is returned as the "downloaded" file. The
  v1 fixture (`tmp_path / "home"`) broke
  `test_python_api_no_new_file_is_an_error_not_a_stale_success`
  exactly that way; the v2 fixture fixes it (see Diagnosis).
- **No production code changed, no assertion changed, no new test
  added.** The fix also heals the disk-truth test in every order
  (it was failing for the same shared-state reason, in-file and
  alone). The restart test's separate standalone failure is
  untouched and recorded in Leftovers.

Worktree `~/workspace/nomorals-2.0-gc-s152`, base `ac28b518` (slice
151 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe — the venv's editable install points
at `~/workspace/nomorals-2.0`, so every run sets
`PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s152/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE148.md` (the failure as recorded)
   and `docs/CAPS_SWEEP_SLICE151.md` (the shared-durable-store
   isolation pattern that fixed the sibling failure), the test
   (`tests/test_downloads_pass53.py:287-310`), the production
   orchestrator (`nomorals/media/downloader.py`: `download()` at
   `:1732`, the guard at `:1768`, the record-on-exhaustion at
   `:2096-2107`), and the failure memory
   (`nomorals/media/download_failures.py`: `dead_kind_for_url`,
   6 h TTL, `no_media` persistent).
2. Reproduced the failure alone at base, then probed the mechanism:
   phantom alone with a clean `NM_HOME` (probe A), the same test a
   second time against the same home (probe B), the full file with
   a clean `NM_HOME` (probe C), and the two neighbouring tests
   alone in clean and real homes (probe D) — inspecting the store
   file each run writes.
3. Fixed with the file-wide autouse fixture from
   `tests/test_downloader.py`; the v1 placement broke an F1 test
   and was diagnosed with a direct probe (probe E) before the v2
   placement. Then re-ran everything (target alone + its file +
   reversed order, the 9-file neighbour set, the shared-state
   files, the census gate, ruff, doctor).
4. The fixture adds 8 non-blank non-comment lines, so the census
   moved by exactly that — regenerated with the documented one-step
   `~/workspace/cap-sweep-scratch/s142/regen_census.py` and updated
   README/SUITE_RUNTIME in the same commit; no `.py` file was
   added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failure at base

```
report = dl.download("https://x.test/a.mp3", dest_dir=tmp_path)
assert report.ok is False, report.summary()
direct_logs = [s for s in report.stages if s.stage == "direct"]
assert direct_logs and direct_logs[0].error_class == "no_media_found", \
    [(s.stage, s.error_class, s.error) for s in report.stages]
AssertionError: [('guard', 'site_error',
    'this link failed recently (no_media) — not re-fetched')]
tests/test_downloads_pass53.py:307: AssertionError
```

The report's only stage is `"guard"`: `download()` returned at
the dead-link guard (`downloader.py:1768-1784`) before the direct
stage ever ran, so there is no `"direct"` stage to assert on —
exactly as slice 148 recorded.

### The probe table

| Probe | Result |
|---|---|
| Phantom alone, real home (base) | **FAIL** at `:307`, guard refusal (`phantom_alone_base.txt`) |
| Phantom alone, clean `NM_HOME` (probe A) | **PASS** (1 passed, `probeA_phantom_alone_clean_home.txt`) |
| Phantom again, SAME clean home (probe B) | **FAIL** at `:307`, identical guard text (`probeB_phantom_second_run_same_home.txt`) |
| Store after probe A (clean home) | exactly one record: `('https://x.test/a.mp3', 'no_media')` — written by the phantom test itself |
| Full file, real home (base) | 21 tests: 18 passed / **3 failed** — phantom, disk-truth, restart (`file_before.txt`) |
| Full file, clean `NM_HOME` (probe C) | 21 tests: 19 passed / **2 failed** — disk-truth + restart; phantom **passes** (`file_clean_home_before.txt`) |
| Disk-truth alone, clean home (probe D) | **PASS** (`probeD_*.txt`) |
| Disk-truth alone, real home (base) | **FAIL** at `:325`, `report.ok is False` (`disktruth_alone_base.txt`) |
| Restart alone, clean home AND real home (probe D) | **FAIL** at `:660`, `play_download_jobs` row missing (`probeD_*.txt`, `restart_alone_base.txt`) |
| Phantom alone, real home (after fix) | **PASS**, twice in a row (`phantom_alone_after.txt`) |
| Full file, real home (after fix) | 21 tests: 20 passed / **1 failed** — restart only (`file_after.txt`) |
| Disk-truth then phantom, real home (after fix) | **PASS** — 2 passed (`phantom_after_disktruth_first.txt`) |

### What the test asserts, what production does, and why order matters

- **The test asserts** (F4: the orchestrator verifies the landed
  file): a fake download returning a path that does not exist on
  disk (`ghost.mp3`, claimed 12,345 bytes) must be rejected —
  `report.ok is False` and the `"direct"` stage must carry
  `error_class == "no_media_found"`.
- **Production does** exactly that — when the failure memory is
  clean. The direct stage runs, the phantom path fails the landed
  file check, the report carries the `no_media_found` direct
  stage. Probe A proves the full test green on a clean memory.
- **Why the outcome depends on order:** the failure memory is
  durable and process-external. `download()` consults it FIRST
  (`_dead_kind_for_url`, `downloader.py:1768`); a live record
  refuses the URL with a `"guard"` stage and the chain never runs.
  `no_media` is a persistent kind (not in `TRANSIENT_KINDS`), so
  one record condemns the URL for the full `DEFAULT_URL_TTL_S`
  (6 h). The real home's store held two records for this URL:

  ```json
  {"ts": 1797347247.21, "site": "https://x.test/a.mp3",
   "exc_type": "no_media", "message": "source= scope=download"}
  {"ts": 1797611362.10, "site": "https://x.test/a.mp3",
   "exc_type": "no_media", "message": "source= scope=download"}
  ```

  the second written Fri Dec 18 16:29:22 UTC, 1 h 38 m before
  diagnosis — inside the 6 h window. And the record's writer is
  the test itself: on a clean run the exhausted chain records
  `no_media` for the URL (`downloader.py:2096-2107`: a
  `NO_MEDIA_FOUND` stage maps to the `"no_media"` memory kind).
  Probe A + probe B prove the self-poisoning end to end: pass on a
  clean home, fail on the second run against the same home, with
  the store holding exactly the one record the first run wrote.
  Other files also download this fixture URL
  (`test_d17p3_proxy_adoption.py`, `test_d17p4_acceptance.py`,
  `test_downloader.py`), so any of their runs can condemn it too —
  but the self-poisoning alone is sufficient to explain the
  failure, and the fix does not depend on which run wrote the
  record, only on the fact that any run can.
- **The disk-truth test is the same disease, in-file.** It reuses
  `https://x.test/a.mp3` with a real file and asserts
  `report.ok is True`; in the full file it runs after the phantom
  test in the same process, so the phantom test's record refuses
  it at the guard (probe C: it fails in the clean-home full-file
  run, passes alone in a clean home, fails alone in the real home).
- **The restart test is a different, standalone failure.** It
  fails alone in a clean home and alone in the real home at
  `:660` — `_play_download_bg` submits the job to the registry
  but no row lands in `play_download_jobs` — with no failure
  memory in its path at all. Not the guard, not order-dependent,
  not this slice's scope; recorded in Leftovers.

### Which side was wrong, and why

Production is right, on two independent pieces of evidence:

- **The guard is the documented design, and it is what the test
  wants.** The guard's comment names the owner report (2026-11-17)
  and the engine-as-choke-point rationale; a link that just failed
  as `no_media` should not be re-fetched for 6 h. The phantom
  test's own contract (F4) is about the direct stage rejecting a
  phantom path — which is the `no_media_found` verdict the guard
  is built on top of, not instead of.
- **The test's failure is a missing isolation, not a wrong
  assertion.** Every assertion in the test matches the contract,
  and the test already knew it shared state in the sibling sense —
  but this file never redirected the memory's home, unlike
  `test_downloader.py`. The repo already solved this exact failure
  mode twice (`test_downloader.py`, slice 151's
  `test_play_audit_fixes.py`); this file simply never got the
  fixture.

The fix therefore changes the test's isolation, not its assertions
and not production.

### The v1 fixture broke an F1 test — diagnosed, then fixed (probe E)

The first version of the fixture put the home at
`tmp_path / "home"`, the literal `test_downloader.py` shape.
The full-file after-run then failed a test that passed before:

```
test_python_api_no_new_file_is_an_error_not_a_stale_success
Failed: DID NOT RAISE <class 'MediaError'>
tests/test_downloads_pass53.py:150
```

It failed alone after the fix but passed alone at base
(`pyapi_alone_base.txt`), so the fixture was the cause — a direct
probe (`probe_pyapi2.py`) found the mechanism: this file passes
`tmp_path` itself as the download target dir, and
`_download_python_api`'s freshness scan (`_fresh_files`,
`tools/media.py`) is recursive (`rglob`). The download call's
cookie resolution opens the `NM_HOME` database during the call,
creating `home/data/nomorals.db`, `nomorals.db-wal` (3.5 MB) and
`nomorals.db-shm` under `tmp_path/home` AFTER the `before`
snapshot — and the scan, which is name-keyed against a top-level
snapshot, sees them as fresh files and returns the largest (the
wal) as the "downloaded" file. That is the F1 stale-success shape
the test exists to forbid, produced by the fixture's placement,
not by production. The v2 fixture moves the home to a sibling
directory from `tmp_path_factory.mktemp("nm_home")`, outside every
target dir, so the scan can never see it; the F1 test passes
again alone and in the full file.

### The fix

```python
@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path_factory, monkeypatch):
    # ... (comment in the file: the guard, the self-poisoning, the
    # sibling-file pattern, and why the home lives outside tmp_path)
    home = tmp_path_factory.mktemp("nm_home")
    monkeypatch.setenv("NM_HOME", str(home))
    _df.clear_failures()
    yield
    _df.clear_failures()
```

Why this shape, and not the alternatives:

- **File-wide autouse, not phantom-test-only.** The whole file
  reads the memory (phantom writes it, disk-truth reads the same
  URL, the F6/F8/F9 download paths run through `download()`), so
  scoping the fixture to one test would leave the next
  order-dependent failure in the same file standing. The
  `test_downloader.py` pattern is file-wide for the same reason.
- **Not a different fixture URL for the phantom test.** A unique
  URL would dodge this one record but leave the file exposed to
  the same cross-run poisoning for every other shared URL — and
  would not fix the disk-truth test, which shares the phantom
  test's URL by design (same-URL success vs phantom contrast).
- **Not a production change.** Weakening the guard (e.g. ignoring
  the memory, or shortening the TTL) would trade a real
  user-facing protection — never re-running a chain against a link
  that just died — for a test-hygiene problem. The guard stays
  exactly as designed.
- **Not a `clear_failures()` call inside the phantom test alone.**
  That would fix this test but not the file's other readers, and
  it would still share the real home (a record written mid-run
  by an earlier test in the same process would survive). The
  per-test tmp home isolates both directions.
- **Not the v1 `tmp_path / "home"` placement.** Proven above to
  break the F1 test by putting the `NM_HOME` database inside the
  recursive freshness scan. The `tmp_path_factory` sibling home
  keeps the isolation with no target-dir collision.
- **No new test added.** The existing tests already cover the
  reject-phantom contract and the disk-truth contract end to end;
  they failed only for want of isolation, so no pin test earns
  its place.

## Before / after

### Target test

| | before (base `ac28b518`) | after |
|---|---|---|
| `test_orchestrator_rejects_phantom_success_path` alone, real home | **FAIL** — `:307`, guard refusal (`phantom_alone_base.txt`) | **PASS** (`phantom_alone_after.txt`) |
| `test_orchestrator_rejects_phantom_success_path` alone, clean `NM_HOME` | **PASS** (`probeA_phantom_alone_clean_home.txt`) | **PASS** (same, via fixture) |
| Same test, second run against the same home | **FAIL** — self-poisoning (`probeB_*.txt`) | **PASS** — second run also passes (`phantom_alone_after_2nd.txt`) |
| Disk-truth first, then phantom (reversed order) | (not run at base; full-file run covers the order) | **PASS** — 2 passed (`phantom_after_disktruth_first.txt`) |

### Its file (`tests/test_downloads_pass53.py`, 21 tests)

| | before | after |
|---|---|---|
| real home | 18 passed / **3 failed** / 0 skipped — phantom, disk-truth, restart | 20 passed / **1 failed** / 0 skipped — restart only, the pre-existing standalone failure |
| clean `NM_HOME` | 19 passed / **2 failed** / 0 skipped — disk-truth + restart; phantom passes | — (fixture makes every run a clean home; the real-home after-run matches the clean-home before-run plus the disk-truth fix) |

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–151 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. (Before run 192 s, after run 193 s.)

### Neighbouring shared-state files

The files that also read/write the download-failure memory
(`tests/test_downloader.py`, `tests/test_downloader_failures.py`,
`tests/test_download_kit_failures.py`) plus the two other files
that download the same fixture URL
(`tests/test_d17p3_proxy_adoption.py`,
`tests/test_d17p4_acceptance.py`) — before in the base
extraction, after in the worktree, each side with a fresh scratch
`NM_HOME` so the polluted real home cannot make the comparison
noisy:

| | before | after |
|---|---|---|
| collected | 99 | 99 |
| passed / failed / skipped | 95 / **4** / 0 | 95 / **4** / 0 |

Same 4 failure names both sides, all pre-existing and unrelated
to this slice: `test_downloader.ToolWiringTests::
test_tool_failure_raises_with_stage_summary` and
`test_downloader_failures::test_subsystem_scan_remainder` (the
same 2 slice 151 recorded),
`test_d17p3_proxy_adoption.py::PumpdeskLeakTests::
test_former_env_reader_no_longer_inherits_download_routing`,
`test_d17p4_acceptance.py::test_doc17_programme_end_to_end`.

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | — (would fail: the fixture adds 8 lines) | **7 passed** after the one-step regen (`regen_census.txt`, `stale_numbers_after.txt`) |

Only the total-line count moved (2,259,199 → 2,259,207: the
fixture's 8 non-blank non-comment lines — the import plus
decorator, def, `home =`, `setenv`, `clear_failures`, `yield`,
`clear_failures`). Test functions, test files, total files,
`nomorals/` lines all unchanged. README.md ("What's built" line,
"Honest status" paragraph, Development comment) and
`docs/SUITE_RUNTIME.md` ("Current measured shape") updated in the
same commit; branch strings moved to
`feat/games-classes-improve-slice152`. No `.py` file was added or
removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| `tests/test_downloads_pass53.py` | 6 errors | **5 errors** |

The 5 after-errors are the identical pre-existing findings, only
shifted +31 lines (`F401` unused `subprocess`, `E402` mid-file
import, `SIM117`, `B905`, function-level `I001`). The 6th
before-error — the top-level `I001` (unsorted import block) — is
GONE after: adding `from nomorals.media import download_failures
as _df` after `from nomorals.core.errors import MediaError` made
the block sorted. No new finding on any line this slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s152/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s152/tmp`.

- Exit code: **0**, single attempt, 254 s (~4.2 min), captured
  directly from the foreground run (the exec backgrounded after
  120 s and completed; exit code read from its delivered result).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 77.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s152/logs/doctor.log`.

## Leftovers

- `test_restart_mid_download_is_reported_once_not_silently_lost`
  (downloads_pass53) — standalone pre-existing failure, not
  order-dependent and not the guard: `_play_download_bg` submits
  the job to the registry but no row lands in
  `play_download_jobs` (`:660`, `rows == []`). Fails alone at base
  in clean and real homes. Needs its own investigation.
- The 4 pre-existing failures in the shared-state files (listed
  above) — identical before and after, not this slice's scope.
- The slots/computer_loop combined-run flakes — not this slice's
  scope; none occurred here.
- The exact run that wrote the second live record for
  `https://x.test/a.mp3` (ts Fri Dec 18 16:29:22 UTC) is not
  pinned — see Diagnosis. The fix makes the question moot for
  this file: no future run's record can reach these tests.
- The v1 fixture lesson, for the next file that needs this
  pattern: when a file passes `tmp_path` itself as a download
  target dir, the isolated home must live OUTSIDE `tmp_path`
  (`tmp_path_factory`), or the `NM_HOME` database lands inside
  the recursive freshness scan. `test_downloader.py`'s
  `tmp_path / "home"` shape is safe there only because its tests
  do not hand `tmp_path` to a recursive-scan download backend.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s152/`: `logs/` (baselines, probes,
order runs, neighbours/shared-state before+after XML, ruff,
doctor log, regen output), `nmhome_probeA/B/C/D/` (isolated-home
probes), `nm_home/` (doctor home), `tmp/` (pytest TMPDIR),
`base-wt/` (`git archive` extraction of base `ac28b518` for the
before-runs), `probe_pyapi.py` / `probe_pyapi2.py` (the v1-fixture
breakage probes). Nothing in scratch is committed.

## Infra note

- The mid-slice exec service restart killed one verification
  command (the v2 targets + full-file run) after its logs were
  only partially written; the worktree was verified intact
  (`git status` showed only the intended edit) and both runs were
  re-run whole — the re-runs are the numbers reported above.
  The doctor run backgrounded after 120 s and completed in
  254 s; its exit code was read from the delivered result.
