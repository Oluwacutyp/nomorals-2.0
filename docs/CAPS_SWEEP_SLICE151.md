# Caps sweep — slice 151: slice-147/148/149 leftover, the order-dependent `test_pick_failed_download_keeps_list`

## What this slice did

Slice 147 recorded `test_pick_failed_download_keeps_list` (in
`tests/test_play_audit_fixes.py:327`) as a new failure in its touched-file
verification, proven **failing alone at base too** (order-dependent,
failing before the converted helper is reached — not a slice effect),
and slices 148/149/150 listed it as pre-existing and untouched. This
slice closes it, diagnosed with evidence before any edit:

- **Production is not wrong.** `_play_pick` refuses a pick whose URL
  the durable download-failure memory condemns, and
  `_pick_fallbacks` skips condemned URLs — that guard is the
  documented tiblaze-lane design (2026-12-02): a link that just died
  is not re-fetched, and the pick's fall-through tries the next source
  instead. The pick test's own first download fails with
  `"DRM protected"` and the test then picks again from the same list —
  exactly the flow the guard is built for — and with a clean memory
  the whole test passes (probe A).
- **The test was wrong — by omission, not by assertion.** It cleared
  one piece of shared state (`PickCache.clear()`) but not the other
  piece its assertion depends on: the durable per-URL failure memory
  (`nomorals/media/download_failures.py`, NM_HOME-resolved store at
  `~/.nomorals/failures/media-download-failures.json`). A live
  (`< 6 h`) `download_error` record for its fixture URL
  `https://youtube.com/watch?v=xyz12345678` — written by an earlier
  run, not by this test — makes `_pick_fallbacks` return `[]` and
  `_play_pick` return the "that link failed recently" text instead of
  `""`, failing the test at line 338 before any download happens.
- **The fix is test-side isolation, in the repo's own established
  pattern.** `tests/test_play_audit_fixes.py` gains the same autouse
  fixture `tests/test_downloader.py` already uses: each test gets its
  own `NM_HOME` (`tmp_path / "home"`) and a cleared failure memory
  before and after. No run's record can refuse the next test's pick
  at the door. No production code changed, no assertion changed, no
  new test added.
- **No same-shape siblings fixed.** The other tests in this file that
  read the failure memory (the resolver chain tests, the fall-through
  tests) are covered by the same file-wide fixture; no other file
  needed the change — the files that already touch this memory
  (`test_downloader.py`, `test_downloader_failures.py`,
  `test_download_kit_failures.py`) carry their own isolation and
  their results are identical before/after (see below).

Worktree `~/workspace/nomorals-2.0-gc-s151`, base `53b0a086` (slice 150
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe — the venv's editable install points at
`~/workspace/nomorals-2.0`, so every run sets
`PYTHONPATH=<worktree>`).
`TMPDIR=~/workspace/cap-sweep-scratch/s151/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE147.md` (the failure as recorded) and
   `docs/CAPS_SWEEP_SLICE148.md` (the same-shape phantom test), the
   test (`tests/test_play_audit_fixes.py:327-350`), the production
   pick code (`nomorals/agents/partner/runtime_media.py`:
   `_play_pick` at `:2072`, `_pick_fallbacks` at `:2166`,
   `_play_send_pick_fallthrough` at `:2199`), and the failure memory
   (`nomorals/media/download_failures.py`: `is_url_dead` /
   `dead_kind_for_url`, 6 h TTL, transient rule).
2. Reproduced the failure alone at base, then probed the mechanism
   with isolated homes: pick alone with a clean `NM_HOME` (probe A),
   full file with a clean `NM_HOME` (probe B), and the in-file
   "poisoner" tests alone with a clean home, inspecting the store
   file each run writes (probe C).
3. Read the on-disk store to find the exact live record condemning
   the fixture URL, and traced every writer of that memory
   (`record_url_failure` callers) plus the single-item send path to
   prove the pick test does not poison itself.
4. Fixed with the file-wide autouse fixture from
   `tests/test_downloader.py`, then re-ran everything (target alone +
   its file + after-the-poisoners order, the 9-file neighbour set,
   the shared-state files, the census gate, ruff, doctor).
5. The fixture adds 7 non-blank non-comment lines, so the census
   moved by exactly that — regenerated with the documented one-step
   `~/workspace/cap-sweep-scratch/s142/regen_census.py` and updated
   README/SUITE_RUNTIME in the same commit; no `.py` file was
   added or removed between the regen and the commit.

## Diagnosis, with probe evidence

### The failure at base

```
ack1 = rt._play_pick(f"{token} 1", "telegram:12345")
assert ack1 == ""  # the ack already posted; nothing to return
AssertionError: assert "“Song” can't be fetched right now — that link
failed recently and nothing else on the list is the same track. Reply
with another number, or /play the song by name." == ''
tests/test_play_audit_fixes.py:338: AssertionError
```

The returned text is the `not fallbacks` branch of `_play_pick`
(`runtime_media.py:2121-2125`): `_pick_fallbacks` returned `[]`, so
the pick never reached the download, the job, or `_wait_play_job`
— exactly as slice 147 recorded.

### The probe table

| Probe | Result |
|---|---|
| Pick alone, real home (base) | **FAIL** at `:338`, same text as slice 147 (`pick_alone_base.txt`) |
| Pick alone, clean `NM_HOME` (probe A) | **PASS** (`.` — 1 passed, `probeA_pick_alone_clean_home.txt`) |
| Full file, real home (base) | 8 failed: the pick test + 7 environment failures (below) |
| Full file, clean `NM_HOME` (probe B) | 7 failed — the pick test **passes**; same 7 environment failures |
| Pick after the two in-file "poisoner" tests, clean home (probe C) | fall-through test records **only** `https://soundcloud.com/a/b` (`download_error`, `source=soundcloud`); no record for the YouTube URL |
| Store after probe A (clean home) | **no `media-download-failures.json` created at all** — the pick test writes no failure record |
| Pick alone, real home (after fix) | **PASS** (`pick_alone_after.txt`) |
| Full file, real home (after fix) | 7 failed — the pick test **passes**; same 7 environment failures |
| Pick after the poisoner tests, real home (after fix) | **PASS** — only the pre-existing fall-through environment failure remains |

### What the test asserts, what production does, and why order matters

- **The test asserts** (BUG #5: a failed pick must not consume the
  list): store one YouTube candidate under a token, pick it with a
  scripted failed download (`"DRM protected"`), expect the ack `""`
  (background job posted), the job to report `sent is False` with a
  "couldn't download" edit, the list still live, then a second pick
  with a scripted success to send and consume the list.
- **Production does** exactly that — when the failure memory is
  clean. `_pick_fallbacks` keeps the picked candidate unless
  `is_url_dead(picked.path_or_url)`; with no record, the pick
  proceeds, the job fails honestly, the list stays live, and the
  second pick sends. Probe A proves the full test green on a clean
  memory.
- **Why the outcome depends on order:** the failure memory is
  durable and process-external. `download_failures` persists its
  ring through `failure_store` to
  `~/.nomorals/failures/media-download-failures.json` (NM_HOME-resolved;
  no test in this file redirected it). A `download_error` record
  condemns its URL for `DEFAULT_URL_TTL_S` (6 h). The store held a
  live record for the test's fixture URL:

  ```json
  {"ts": 1797609816.84, "site": "https://youtube.com/watch?v=xyz12345678",
   "exc_type": "download_error", "message": "source=youtube scope=download"}
  ```

  written 2026-12-18 16:03:36 UTC (09:03:36 MST), age 1.71 h at
  diagnosis — inside the 6 h window. `dead_kind_for_url` returns
  `"download_error"` (a persistent kind, not in `TRANSIENT_KINDS`),
  so `is_url_dead` is `True` at the test's first line and
  `_pick_fallbacks` returns `[]`. Whether the test passes is
  therefore decided by **what earlier runs left in the shared store
  on this box**, not by anything in the test or in production — the
  run that passes in one hour fails in the next once a record lands,
  and passes again once it ages out. That is the order-dependence:
  cross-run shared durable state, not in-process test order (there
  is no order shuffling in this repo, and probe B shows the full
  file passing the pick test with a clean home).
- **The exact writing run is not pinned — and does not need to be.**
  The only `download_error` writers into this memory are the
  by-name fall-through (`runtime_media.py:8109`,
  `record_url_failure(cand_path, classify_failure(reason),
  source=kind)`) and `MediaDownloader.download`
  (`nomorals/media/downloader.py:2107`); the only test file using
  this fixture URL is `test_play_audit_fixes.py` (grep for
  `xyz12345678` across `tests/` and `nomorals/`). The in-file
  recorder proven by probe C writes only the SoundCloud URL, and
  the pick test itself writes nothing (probe A: no store file
  created — the single-item send path
  `_play_send_in_chat_result` records no plain download failure,
  only a wrong file). The record's timestamp falls inside slice
  147's verification-run window, but no single writing test is
  identified; the fix does not depend on which run wrote it, only
  on the fact that any run can.
- **The test does not poison itself.** Between its two picks, job 1's
  `"DRM protected"` failure goes through
  `_play_send_pick_fallthrough` → `_play_send_in_chat_result`, which
  returns `"couldn't download the audio: DRM protected"` without
  recording — so the second pick's `_pick_fallbacks` still sees a
  live URL. Probe A (clean home, full test green) proves this
  end to end.

### Which side was wrong, and why

Production is right, on two independent pieces of evidence:

- **The guard is the documented design, and it is what the test
  wants.** `_pick_fallbacks`' docstring says URLs "the failure
  memory already condemned are skipped". Condemning a link that
  failed 1.7 h ago is the feature working — a real user re-picking
  that link minutes after it died should not re-download it. The
  pick test's own contract (BUG #5) is about a failed pick not
  consuming the list, which is the `on_sent`-only consume in
  `_play_pick` — untouched and working.
- **The test's failure is a missing isolation, not a wrong
  assertion.** Every assertion in the test matches the contract,
  and the test already knew it shared state — it calls
  `PickCache.clear()` at the start — but it cleared only the pick
  cache, not the failure memory the pick path also reads. The repo
  already solved this exact failure mode elsewhere:
  `tests/test_downloader.py`'s autouse fixture comment says
  "tests that reuse fixture URLs must not share one home, or one
  test's recorded failure refuses the next test's download at the
  door." This file simply never got that fixture.

The fix therefore changes the test's isolation, not its assertions
and not production.

### The fix

```python
@pytest.fixture(autouse=True)
def _isolated_download_failure_home(tmp_path, monkeypatch):
    # The pick (BUG #5) reads the DURABLE per-URL failure memory
    # (nomorals/media/download_failures.py, NM_HOME-resolved store):
    # _play_pick refuses a pick whose URL a failure record condemns.
    # The fixture URLs in this file are shared across the suite, and
    # a record written by ANY earlier run (this file's fall-through
    # tests, another file, another slice's run) lives 6h in the real
    # ~/.nomorals store — so test_pick_failed_download_keeps_list
    # failed alone at base whenever the store held a live record for
    # its https://youtube.com/watch?v=xyz12345678 candidate, while
    # passing with a clean home. Same isolation pattern as
    # tests/test_downloader.py: each test gets its own home and a
    # cleared memory, so no run's record can refuse the next test's
    # pick at the door.
    monkeypatch.setenv("NM_HOME", str(tmp_path / "home"))
    _df.clear_failures()
    yield
    _df.clear_failures()
```

Why this shape, and not the alternatives:

- **File-wide autouse, not pick-test-only.** The whole file reads
  the memory (the resolver demotes dead URLs in the chain tests;
  the fall-through tests both read and write it), so scoping the
  fixture to one test would leave the next order-dependent failure
  in the same file standing. The `test_downloader.py` pattern is
  file-wide for the same reason.
- **Not a different fixture URL for the pick test.** A unique URL
  would dodge this one record but leave the file exposed to the
  same cross-run poisoning for every other shared URL (the
  fall-through tests reuse `https://soundcloud.com/a/b` and the
  same YouTube URL) — symptom-level, and it would not fix the
  cause.
- **Not a production change.** Weakening `_pick_fallbacks` (e.g.
  ignoring the memory, or shortening the TTL) would trade a real
  user-facing protection — never re-picking a link that just died
  — for a test-hygiene problem. The guard stays exactly as
  designed.
- **Not a `clear_failures()` call inside the pick test alone.**
  That would fix this test but not the file's other readers, and
  it would still share the real home (a record written mid-run
  by an earlier test in the same process would survive). The
  per-test tmp home isolates both directions.
- **No new test added.** The existing test already covers the
  keep-list contract end to end (failed pick keeps the list,
  successful pick consumes it); it failed only for want of
  isolation, so no pin test earns its place.

### The 7 other failures in this file — pre-existing, untouched

The full-file runs (before and after, clean home and real home)
fail the same 7 tests, none of them the pick test and none touched
by this slice:

- `test_chain_continues_past_boomplay_to_downloadable`,
  `test_chain_returns_nondownloadable_when_nothing_downloadable`,
  `test_chain_prefers_first_nondownloadable`,
  `test_search_candidates_excludes_nondownloadable` — live network
  in this cell: the unmocked Audiomack source returns real hits
  (e.g. `assert 'audiomack' == 'openverse'`), so the mocked chain
  never wins. `_chain_ctx` mocks every source in
  `MUSIC_SEARCH_SOURCES` except Audiomack.
- `test_fallthrough_swaps_queue_to_delivered`,
  `test_fallthrough_first_success_leaves_queue`,
  `test_send_success_keeps_item_in_queue` — the fake engines return
  paths like `/tmp/yt.mp3` / `/tmp/s.mp3` that do not exist on this
  box, so the download-acceptance verify rejects them
  (`sent is False`). They fail identically alone at base in a clean
  home.

These are environment failures in this cell, not slice effects, and
not this slice's scope; the failure names are identical before and
after.

## Before / after

### Target test

| | before (base `53b0a086`) | after |
|---|---|---|
| `test_pick_failed_download_keeps_list` alone, real home | **FAIL** — `:338`, "can't be fetched right now — that link failed recently" (`pick_alone_base.txt`) | **PASS** (`pick_alone_after.txt`) |
| `test_pick_failed_download_keeps_list` alone, clean `NM_HOME` | **PASS** (`probeA_pick_alone_clean_home.txt`) | **PASS** (same, via fixture) |
| after the two in-file poisoner tests, real home | (not run at base; full-file run covers the order) | **PASS** — only the pre-existing fall-through environment failure remains (`pick_after_poisoners_after.txt`) |

### Its file (`tests/test_play_audit_fixes.py`, 28 tests)

| | before | after |
|---|---|---|
| real home | 20 passed / **8 failed** / 0 skipped — pick + 7 environment | 21 passed / **7 failed** / 0 skipped — the same 7 environment failures, pick now passes |
| clean `NM_HOME` | 21 passed / **7 failed** / 0 skipped (`probeB_fullfile_clean_home.txt`) | — (fixture makes every run a clean home; the real-home after-run matches the clean-home before-run exactly) |

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–150 set. Before run in a
`git archive` extraction of base (`base-wt/`); after run in the
worktree.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1** |

Identical. (Before run 184 s, after run 196 s.)

### Neighbouring shared-state files

The files that also read/write the download-failure memory
(`tests/test_downloader.py`, `tests/test_downloader_failures.py`,
`tests/test_download_kit_failures.py`) — before in the base
extraction, after in the worktree:

| | before | after |
|---|---|---|
| collected | 88 | 88 |
| passed / failed / skipped | 86 / **2** / 0 | 86 / **2** / 0 |

Same 2 failure names both sides, both pre-existing and unrelated
to this slice: `test_downloader.ToolWiringTests::
test_tool_failure_raises_with_stage_summary` and
`test_downloader_failures::test_subsystem_scan_remainder`.

### Census gate

| | before | after |
|---|---|---|
| `tests/test_stale_numbers.py` (7 tests) | — (would fail: the fixture adds 7 lines) | **7 passed** after the one-step regen (`regen_census.txt`, `stale_numbers_after.txt`) |

Only the total-line count moved (2,259,192 → 2,259,199: the
fixture's 7 non-blank non-comment lines). Test functions, test
files, total files, `nomorals/` lines all unchanged. README.md
("What's built" line, "Honest status" paragraph, Development
comment) and `docs/SUITE_RUNTIME.md` ("Current measured shape")
updated in the same commit; branch strings moved to
`feat/games-classes-improve-slice151`. No `.py` file was added or
removed between the regen and the commit.

### Ruff

| | before | after |
|---|---|---|
| `tests/test_play_audit_fixes.py` | 2 errors: `F401` (`pytest` imported but unused) + pre-existing `I001` (unsorted import block in `_chain_ctx`) | **1 error**: only the pre-existing `I001` — the fixture uses `pytest`, so the `F401` is gone. No new issue introduced. |

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s151/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s151/tmp`.

- Exit code: **0**, single attempt, 233 s (3m53s), captured directly
  from the foreground run.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs not built — pure-Python fallbacks; frida/gdb not
  provisioned on this machine yet (provision on demand).
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s151/logs/doctor.log`.

## Leftovers

- `test_orchestrator_rejects_phantom_success_path` (order-dependent,
  fails alone at base) — separate slice, not this one; untouched.
- The 7 environment failures in `tests/test_play_audit_fixes.py`
  (live Audiomack hits in the chain tests; missing `/tmp/*.mp3`
  fixture files in the fall-through/send-success tests) — pre-existing
  in this cell, not this slice's scope; failure names identical
  before and after.
- The 2 pre-existing failures in the shared-state files
  (`test_tool_failure_raises_with_stage_summary`,
  `test_subsystem_scan_remainder`) — identical before and after,
  not this slice's scope.
- The slots/computer_loop combined-run flakes — not this slice's
  scope; none occurred here.
- The exact run that wrote the condemning record for
  `https://youtube.com/watch?v=xyz12345678` (ts 2026-12-18
  16:03:36 UTC) is not pinned — see Diagnosis. The fix makes the
  question moot for this file: no future run's record can reach
  these tests.

## Scratch

`~/workspace/cap-sweep-scratch/s151/`: `logs/` (baselines, probes,
order runs, neighbours/shared-state before+after XML, ruff,
doctor log, regen output), `nmhome_probeA/B/C/` (isolated-home
probes), `nm_home/` (doctor home), `tmp/` (pytest TMPDIR),
`base-wt/` (`git archive` extraction of base `53b0a086` for the
before-runs). Nothing in scratch is committed.
