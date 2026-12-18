# Caps sweep — slice 154: the 4 pre-existing failures in the shared-state downloader files

## What this slice did

Slices 151 and 152 ran the shared-state downloader files
(`tests/test_downloader.py`, `tests/test_downloader_failures.py`,
`tests/test_download_kit_failures.py`, plus the two other files that
download the same fixture URL, `tests/test_d17p3_proxy_adoption.py`
and `tests/test_d17p4_acceptance.py` — 99 tests) as neighbours of the
durable-failure-memory work and recorded 95 passed / 4 failed,
identical before/after in both slices — "the 2 slice-151 recorded +
2 d17 pre-existing". Slice 153 did not re-run them and listed them
as remaining leftovers. This slice closes all 4, each diagnosed with
evidence before any edit — and they do NOT share one root cause:

- **F1 — `test_tool_failure_raises_with_stage_summary`
  (`tests/test_downloader.py`) — production was wrong.** The
  `media_download` tool used to raise `report.summary()` — the
  stage-by-stage failure plus the likely cause. The
  `download_service` refactor routed the tool through
  `download_media` and the raise became the bare likely-cause
  string, dropping the stage summary the tool contract pins. The
  fix restores the summary at the tool's raise, rebuilt from what
  the service preserves (stage names, likely cause, hint).
- **F2 — `test_subsystem_scan_remainder`
  (`tests/test_downloader_failures.py`) — the test was wrong, by
  pinning a path that exists nowhere.** It scans
  `/home/hatch/workspace/nm116-tree`, an absolute path on the
  author's cell that exists in no other checkout (not this cell,
  not the repo, not the user's box) — and the scanner reads a
  missing path as zero findings, so the pin failed at
  `len(remainder) == 2`. The fix re-points the scan at the repo
  under test and re-pins the remainder to the 4 deliberate
  broad-except sites the current code actually has (the 2 probe
  fall-throughs plus 2 never-break guards added with the pin).
- **F3 — `test_former_env_reader_no_longer_inherits_download_routing`
  (`tests/test_d17p3_proxy_adoption.py`) and F4 —
  `test_doc17_programme_end_to_end`
  (`tests/test_d17p4_acceptance.py`) — one shared root cause: the
  durable failure memory, missing isolation.** Both download the
  shared fixture URL `https://x.test/a.mp3` through
  `MediaDownloader.download()`, which refuses a condemned URL at
  the guard before any stage runs. The d17p3 file's own
  fully-failing cycle records `site_error` for that URL, so the
  later PumpdeskLeak test meets the guard — and the record poisons
  d17p4's step 4 in the same process; the real home additionally
  holds a live `no_media` record for the URL. Neither file ever
  redirected the memory's home (and d17p4's own `clear_failures()`
  calls clear the proxylab failures, not this memory). The fix is
  the established isolation pattern: a file-wide autouse fixture
  giving each test its own `NM_HOME` and a cleared memory, home
  outside `tmp_path` (slice-152 v2 shape).
- **No assertion weakened, no test skipped, no new test added.**
  The existing tests already cover their contracts end to end;
  each failed only for the cause above.

Worktree `~/workspace/nomorals-2.0-gc-s154`, base `9f5d78bd` (slice
153 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe — the venv's editable install points
at `~/workspace/nomorals-2.0`, so every run sets
`PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s154/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE151.md` and
   `docs/CAPS_SWEEP_SLICE152.md` (the 4 failure names as recorded)
   and `docs/CAPS_SWEEP_SLICE153.md` (the neighbour set), then the
   four failing tests and the production code each exercises.
2. Reproduced all 4 at base: the 5-file set in the real home (9
   failed — the 4 recorded plus 5 more that pass in a clean home)
   and in a clean `NM_HOME` (exactly the 4 recorded, 95/4/0); then
   each failing test alone in clean and real homes.
3. Probed each root cause separately before deciding which side
   was wrong: the tool/service round-trip (probe F1), the scanner
   on the current tree vs the missing tree (probe F2), and the
   poisoner for the two guard failures (d17p3 alone in a clean
   home, d17p3+d17p4 in a clean home, the 3 downloader files +
   d17p4 without d17p3, the real home's store file).
4. Fixed per diagnosis, then re-ran everything (each target alone
   clean + real, the 5-file set real + clean + reversed order, the
   9-file neighbour set before/after, the other `media_download`
   tool callers before/after, the census gate, ruff, doctor).
5. The fixes add 26 non-blank non-comment lines, so the census
   moved by exactly that — regenerated with the documented
   one-step `~/workspace/cap-sweep-scratch/s142/regen_census.py`
   and updated README/SUITE_RUNTIME in the same commit; no `.py`
   file was added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failures at base (clean `NM_HOME`, 5-file set)

```
ToolWiringTests.test_tool_failure_raises_with_stage_summary
    self.assertIn("direct", text)
    AssertionError: 'direct' not found in 'network unreachable'
    tests/test_downloader.py:598

test_subsystem_scan_remainder
    assert len(remainder) == 2
    AssertionError: assert 0 == 2
    tests/test_downloader_failures.py:441

PumpdeskLeakTests.test_former_env_reader_no_longer_inherits_download_routing
    report = self.dl.download("https://x.test/a.mp3")
    self.assertTrue(report.ok)
    AssertionError: False is not true
    tests/test_d17p3_proxy_adoption.py:227

test_doc17_programme_end_to_end
    report = dl.download("https://x.test/a.mp3")
    assert report.ok
    AssertionError: assert False
    tests/test_d17p4_acceptance.py:195
```

### The probe table

| Probe | Result |
|---|---|
| 5 files, real home (base) | 90 passed / **9 failed** — the 4 recorded + 5 d17p3 receipt/env tests (`shared_base.txt`) |
| 5 files, clean `NM_HOME` (base) | 95 passed / **4 failed** — exactly the recorded 4 (`shared_base_cleanhome.txt`) |
| F1 alone, clean home (base) | **FAIL** at `:598` |
| F1 alone, real home (base) | **FAIL** at `:598` — standalone, not order-dependent |
| F2 alone, clean home (base) | **FAIL** at `:441`, `0 == 2` |
| F2 alone, real home (base) | **FAIL** at `:441` — standalone, not order-dependent |
| F3 alone, clean home (base) | **PASS** |
| F3 alone, real home (base) | **FAIL** at `:227` |
| F4 alone, clean home (base) | **PASS** |
| F4 alone, real home (base) | **FAIL** at `:195` |
| d17p3 file alone, clean home (base) | 9 passed / **1 failed** — PumpdeskLeak; store holds exactly one record: `('https://x.test/a.mp3', 'site_error')` (`d17p3_alone_clean.txt`) |
| d17p3 + d17p4, clean home (base) | **2 failed** — PumpdeskLeak + end-to-end (`p34_clean.txt`) |
| 3 downloader files + d17p4 (no d17p3), clean home (base) | d17p4 **PASSES**; only F1 + F2 fail (`nod17p3_clean.txt`) |
| Real home's store | live `no_media` record for `https://x.test/a.mp3`, ts 1797611362.10, age 2.26 h at diagnosis (inside the 6 h TTL) — the record slice 152 documented |
| F1 probe: `report.summary()` (probe F1) | stage lines + `likely cause: network unreachable` + `hint: add proxies` — exactly what the test wants |
| F1 probe: `download_media` on the same report | `svc.stages == ['direct', 'proxy', 'browser']`, `svc.likely_cause == 'network unreachable'`, `svc.hint == 'add proxies'` — the service preserves everything the summary needs |
| F1 probe: the tool itself | raises `MediaError 'network unreachable'` — the bare cause, no stages (`probe_f1.txt`) |
| F2 probe: scan of the current worktree, noqa respected | 0 findings |
| F2 probe: scan of the current worktree, noqa disabled | exactly 4 E104 findings in `downloader.py`, 0 in `downloader_failures.py` — the 2 probe fall-throughs + "the check never breaks a chain" + "unlabelled = free" (`probe_f2.txt`) |
| F2 probe: scan of the missing nm116-tree paths | 0 findings — a missing path scans as nothing, silently |

### F1 — the tool dropped the stage summary in a refactor (production wrong)

- **The test asserts** (tool wiring): a failed `media_download`
  raises `MediaError` whose text names every stage tried
  (`"direct"`, `"proxy"`, `"browser"`) and labels the likely
  cause (`"likely cause"`).
- **Production does** only half of it: it raises the bare
  likely-cause string (`'network unreachable'`).
- **Why production is wrong:** at the commit that introduced the
  test (`e6a9545e`, Dec 8), the tool called `MediaDownloader`
  directly and raised `MediaError(report.summary())` — and
  `DownloadReport.summary()`'s own docstring says "Human-readable
  failure report. Never a bare 'download failed'." The later
  `download_service` refactor routed the tool through
  `download_media` and the raise became
  `MediaError(svc.likely_cause or svc.failure or "download
  failed")`. No caller of `.summary()` remains in
  `tools/media.py` — the refactor dropped the only use. Probe F1
  proves the service still preserves everything the summary
  needs (`svc.stages`, `likely_cause`, `hint`); the tool just
  stopped using it.
- **The fix** (production, `nomorals/tools/media.py`,
  `media_download`): rebuild the summary at the raise from what
  the service preserves — `download failed: <url>`, one numbered
  stage line per tried stage, `likely cause: <cause>`,
  `hint: <hint>` — in `DownloadReport.summary()`'s shape. The
  per-stage error detail is not rebuilt: the service flattens
  stages to names (`_run_chain` keeps only `tried()`), so the
  tool's summary lists stages without their per-stage errors —
  which is all the test pins and all the service carries.
- **Not a test change:** the test pins the contract as it shipped
  in `e6a9545e`; the contract is still the right one (a caller
  seeing the error should know which stages were even tried).
  No other test asserts on the tool's failure text (grep over the
  other `media_download` callers finds only success-path
  assertions), and the three other files exercising the tool pass
  identically before/after (see below).

### F2 — the scan pin points at a tree that exists nowhere (test wrong)

- **The test asserts** (scan pin): with noqa respected, the
  downloader subsystem scans clean; with noqa disabled, the
  remainder is exactly 2 E104 findings in `downloader.py`, the
  two deliberate probe fall-throughs ("try the other verb",
  "hand-unescape the common case").
- **What actually happens:** the test scans
  `/home/hatch/workspace/nm116-tree`, which does not exist — in
  this cell, in the repo, or on the user's box. `error_scan.scan`
  reads a missing path as zero findings, silently, so the pin
  fails at `len(remainder) == 2` with 0. The only other
  hardcoded-tree reference in the suite is
  `tests/test_music_tools.py`'s `/home/hatch/workspace/devon` —
  a different tree; no `nm116*` path exists anywhere under
  `~/workspace`, and `git log --all -S "nm116-tree"` shows the
  path was introduced in `e6a9545e` and never existed in the
  repo. A test that can only pass on the author's original cell
  is a test bug, not an environment gap.
- **Why re-pointing at the live tree is the right fix, and why
  the count moves 2 → 4:** the pin's intent (module docstring:
  "a scan pin asserting the subsystem remainder is exactly those
  [deliberate] sites") is a property of the code under test, not
  of a frozen snapshot. Probe F2 shows the current
  `downloader.py` has exactly 4 E104 sites with noqa disabled
  and 0 with noqa respected. The 2 extra sites are the same
  shape as the original 2 — deliberate never-break guards whose
  handlers ignore the exception value on purpose, all
  noqa-marked: the dead-link check (`_dead_link_recently`,
  "the check never breaks a chain", returns `False`) and the
  proxy-tier default (`normalize_tier` failure → `"free"`,
  "unlabelled = free"). Both first appear in `e6a9545e`, the
  same commit as the pin — the frozen tree predates them, which
  is why it pinned 2. Narrowing them to silence E104 would mean
  touching the exception value (logging/recording in hot paths)
  for no user benefit — binding `as e` alone does not satisfy
  E104, which fires when the body never *uses* the value — so
  the honest fix is to re-pin the remainder to the 4 deliberate
  sites with all four contexts asserted.
- **The fix** (test, `tests/test_downloader_failures.py`): scan
  the repo holding the test file
  (`Path(__file__).resolve().parents[1]`), assert the remainder
  is exactly the 4 E104 sites with all four contexts, and update
  the module docstring ("exactly those two sites" → "exactly the
  four deliberate broad-except sites"). No production code
  changed; no `sys.path` insertion remains.

### F3 + F4 — one shared cause: the durable failure memory, missing isolation (tests wrong)

- **The tests assert:** F3 — a download through the pool with
  the proxy env genuinely absent succeeds (`report.ok`) and
  pumpdesk's `_proxy_for` sees no proxy during the fetch; F4
  step 4 — a downloader-shaped chain (direct fails, first pool
  proxy fails, second lands the file) succeeds (`report.ok`)
  and folds its receipts.
- **What actually happens:** both downloads are refused at the
  guard before any stage runs — the report's only stage is
  `"guard"` with `"this link failed recently (...) — not
  re-fetched"`. (The guard is the documented dead-link bound,
  owner report 2026-11-17; production is right to refuse.)
- **Why the outcome depends on order — proven, not assumed:**
  - F3 passes alone in a clean home, fails alone in the real
    home. The real home's store holds a live `no_media` record
    for `https://x.test/a.mp3` (persistent kind, 6 h TTL, age
    2.26 h).
  - F3 fails in its own file alone in a clean home, and the
    store then holds exactly one record for the URL:
    `site_error`, written by the file's own run. The writer is
    the file's fully-failing cycle
    (`EnvInvarianceTests.test_env_identical_across_success_and_failure_cycles`,
    which runs a cycle where every attempt fails and asserts
    `report.ok is False`): on exhaustion the downloader records
    the chain's kind (`downloader.py:2096-2107` — a chain whose
    stages carry `site_error` records `site_error`). `site_error`
    is transient, so the record condemns only for 10 min — but
    PumpdeskLeak runs seconds later in the same process, inside
    the window. F3 does not poison itself: it passes alone in a
    clean home.
  - F4 passes alone in a clean home and fails alone in the real
    home (same live `no_media` record). In the clean-home
    5-file run it fails because d17p3 runs first in the same
    process and its record is live when step 4 downloads — the
    d17p3+d17p4 clean-home run fails both, while the 3
    downloader files + d17p4 (no d17p3) clean-home run passes
    d17p4. F4 does not poison itself either (on success nothing
    is recorded).
  - d17p4's own `clear_failures()` calls (lines 90, 228) clear
    the **proxylab** failures
    (`nomorals.tools.proxylab_failures`), not the
    download-failure memory — and no test in either file ever
    redirected the memory's home. That is the missing isolation.
- **The fix** (test-side, both files): the file-wide autouse
  fixture from `tests/test_downloader.py` — each test gets its
  own `NM_HOME` and a cleared download-failure memory before and
  after. The home lives OUTSIDE `tmp_path`
  (`tmp_path_factory.mktemp("nm_home")`, the slice-152 v2 shape):
  d17p4's own `home` dir is a download target dir
  (`_dest_dir` resolves under `ctx.home`), and d17p3 hands temp
  dirs to download backends, so a home under a target dir would
  land inside a recursive freshness scan. No production code
  changed, no assertion changed, no new test added — the
  existing tests already cover their contracts end to end.

## Before / after

### Target tests (each alone)

| Test | before, clean home | before, real home | after, clean home | after, real home |
|---|---|---|---|---|
| F1 `test_tool_failure_raises_with_stage_summary` | **FAIL** `:598` | **FAIL** `:598` | **PASS** | **PASS** |
| F2 `test_subsystem_scan_remainder` | **FAIL** `:441`, `0 == 2` | **FAIL** `:441` | **PASS** | **PASS** |
| F3 `test_former_env_reader_no_longer_inherits_download_routing` | **PASS** | **FAIL** `:227` | **PASS** | **PASS** |
| F4 `test_doc17_programme_end_to_end` | **PASS** | **FAIL** `:195` | **PASS** | **PASS** |

### The shared-state files (5 files, 99 tests)

| | before (base `9f5d78bd`) | after |
|---|---|---|
| real home | 90 passed / **9 failed** / 0 skipped — the 4 recorded + 5 d17p3 receipt/env tests failing on the real home's live record | **99 passed / 0 failed** / 0 skipped (`shared_after.txt`) |
| clean `NM_HOME` | 95 passed / **4 failed** / 0 skipped | **99 passed / 0 failed** / 0 skipped (`shared_after_cleanhome.txt`) |
| reversed file order, real home | — (not run at base) | **99 passed / 0 failed** / 0 skipped (`shared_after_reversed.txt`) |

The 5 extra real-home failures at base are the same disease the
fixtures heal: d17p3's receipt/env tests hit the real home's live
`no_media` record for the shared fixture URL before the fixture
existed. In a clean home they passed at base and still pass.

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–153 set. Before run in
a `git archive` extraction of base (`base-wt/`); after run in the
worktree. Each side with a fresh scratch `NM_HOME`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1** |

Identical. (Before run 223 s, after run 204 s.)

### Other `media_download` tool callers (F1 production-change check)

`test_social_download_unified.py`,
`test_gapfix_mdundo_demoted.py`, `test_play_send.py` — the other
files exercising the `media_download` tool. Before in the base
extraction, after in the worktree.

| | before | after |
|---|---|---|
| collected | 54 | 54 |
| passed / failed / skipped | 51 / **3** / 0 | 51 / **3** / 0 |

Same 3 failure names both sides, all pre-existing and unrelated
to this slice: `TestPicklistTiebreak::
test_gated_tiebreak_mp3pm_before_mdundo`,
`TestPicklistTiebreak::
test_local_write_failure_does_not_condemn_kind`,
`ChatSendTests::test_play_send_in_chat_success`.

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | **1 failed** — the fixes add 26 lines, the pinned count was stale (`stale_numbers_before_regen.txt`) | **7 passed** after the one-step regen (`stale_numbers_after.txt`) |

Only the total-line count moved (2,259,218 → 2,259,244: the F1
raise rebuild +6 `nomorals/` lines, the two fixtures +9 lines
each, the F2 re-pin +2). Test
functions, test files, total files, `nomorals/` files all
unchanged; `nomorals/` lines 1,471,455 → 1,471,461. README.md
("What's built" line, "Honest status" paragraph, Development
comment) and `docs/SUITE_RUNTIME.md` ("Current measured shape")
updated in the same commit; branch strings moved to
`feat/games-classes-improve-slice154`. No `.py` file was added or
removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| touched files (`nomorals/tools/media.py`, `tests/test_downloader.py`, `tests/test_downloader_failures.py`, `tests/test_d17p3_proxy_adoption.py`, `tests/test_d17p4_acceptance.py`) | 22 errors | **22 errors** |

The 22 after-errors are the identical pre-existing findings, only
the `I001` in `nomorals/tools/media.py` shifted +15 lines
(`:962` → `:977`) from the F1 raise rebuild. No new finding on
any line this slice changed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s154/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s154/tmp`.

- Exit code: **0**, single attempt, 253 s (4m13s), captured directly
  from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; frida/gdb not
  provisioned on this machine (provision on demand).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s154/logs/doctor.log`.

## Leftovers

- The 3 pre-existing failures in the other `media_download`
  tool callers (`test_gated_tiebreak_mp3pm_before_mdundo`,
  `test_local_write_failure_does_not_condemn_kind`,
  `test_play_send_in_chat_success`) — identical before and after,
  not this slice's scope.
- The exact run that wrote the real home's live `no_media`
  record for `https://x.test/a.mp3` (ts 1797611362.10) is not
  pinned — see Diagnosis. The fixtures make the question moot for
  these files: no future run's record can reach these tests.
- The `_play_dl_db()` swallow note from slice 153 stands: a broad
  `except` → `None` turns a missing fake method into silent empty
  results. Not this slice's scope.
- Live-box proof (Telegram/WhatsApp taps, user's Windows box) is
  not claimed — this VM only.

## Scratch

`~/workspace/cap-sweep-scratch/s154/`: `logs/` (baselines, probes,
order runs, neighbours/shared-state before+after XML, ruff,
doctor log, regen output), `nmhome_*` (isolated-home probes),
`nm_home/` (doctor home), `tmp/` (pytest TMPDIR),
`base-wt/` (`git archive` extraction of base `9f5d78bd` for the
before-runs), `probe_f1.py` / `probe_f2.py` (the F1/F2 diagnosis
probes). Nothing in scratch is committed.
