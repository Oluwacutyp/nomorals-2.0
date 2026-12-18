# CAPS sweep — slice 108: `test_9_boomplay_search_live` (slice-99 leftover)

Base: `4ccfd5fb` (slice 107). Branch: `feat/games-classes-improve-slice108`.
Worktree: `~/workspace/nomorals-2.0-gc-s108`. Scratch:
`~/workspace/cap-sweep-scratch/s108/` (probe, baseline/after logs,
base-tree extraction, doctor log).

## The failing test

`tests/test_fix17_weaknesses.py::test_9_boomplay_search_live` (line 961):

- Query: `BoomplaySource().search("Burna Boy", limit=3)`.
- Asserts the result is non-empty and every candidate has a title and a
  URL starting `https://www.boomplay.com/songs/`.
- Skip logic before this slice: skip **only** when `search()` raises
  (`except Exception → pytest.skip("no network …")`).
- `BoomplaySource.search` never raises — every failure path degrades to
  `[]` — so the skip could never trigger on an unreachable site, and the
  test failed with `assert []`.

## Diagnosis

### 1. Live behaviour in this cell (probe `s108/probe_boomplay.py`)

Raw urllib calls mirroring the two production legs, then the real source:

- DNS resolves (`www.boomplay.com` → `198.18.158.9`, sandbox egress).
- Homepage: `RemoteDisconnected` on one run, HTTP 403 on the next.
- SPA search (`/search/music/Burna%20Boy`) and plain fallback
  (`/search?q=Burna+Boy`): **HTTP 403 with a Cloudflare "Just a
  moment..." challenge page**. (One run the 403 error body itself could
  not even be fully read — `IncompleteRead`.)
- `BoomplaySource().search("Burna Boy", limit=3)` returns `[]` in
  ~1.6 s, no exception.

Verdict: **the cell cannot reach the site** — Cloudflare bot-challenges
the sandbox egress (403), with per-request flakiness between 403 and a
dropped connection. This is not "site down" (it answers) and not "the
query genuinely has no results" ("Burna Boy" is Boomplay's most obvious
query). The non-live assertions must still be exercised somewhere: the
mocked parse test (`test_9_boomplay_browser_search_parses_song_entries`)
covers parsing, and the live assertions run on a reachable box.

### 2. Suite convention for live tests

No `NM_LIVE_TESTS` gate, no `live` marker. The convention lives in the
music-source failure memory (`nomorals/media/download_failures.py`,
`nomorals/media/sources.py`):

- `AudioSource._get` never raises; on failure it records
  `self._last_get_error = (classify_failure(exc), url)` and returns `""`.
- `BaseScrapeSource.search` / `_JsonApiSource.search`: when a fetch
  returns empty **and** `_last_get_error` is set, they call
  `record_search_failure(name, kind, url)` — "a failed search fetch is
  recorded in the failure memory instead of vanishing into an empty
  result". A clean empty page records nothing.
- `last_search_failure(source)` (600 s TTL) is the read side: "a clean
  search returning [] is NOT a failure". The resolver sweep uses it to
  render `"<name>-search — failed: <kind>"` instead of `"no results"`.
- Pinned in `tests/test_gapfix_musicsweep.py`:
  `test_netnaija_timeout_is_search_failure` (timeout → `"timeout"`) and
  `test_clean_empty_search_stays_no_result` (empty HTML → `None`), with
  an autouse fixture isolating `NM_HOME` + `clear_failures()`.

### 3. Silent-swallow verdict: a genuine production defect

`BoomplaySource` was the odd one out in that framework:

- `BoomplaySource._session_fetch` swallowed every exception into `""`
  with only a log line — it never set `_last_get_error` (unlike `_get`).
- `BoomplaySource.search` never called `record_search_failure` on
  either leg (unlike both sibling frameworks).

Probe proof at base: after `search()` returned `[]`,
`src._last_get_error` was `('http_403',
'https://www.boomplay.com/search?q=Burna+Boy')` — the evidence existed
on the instance — but `last_search_failure("boomplay")` was `None`: the
failure was recorded nowhere, so the sweep would also have reported
`"boomplay-search — no results"` for a site that 403'd. Returning `[]`
is still the correct *return* (the chain contract is "never raises");
the defect is that the failure was indistinguishable from "no results"
everywhere downstream.

## Decision: fix on both sides

- **Production-side** (the defect): surface the failure through the
  established typed-error path — `_last_get_error` +
  `record_search_failure` with the existing `classify_failure` kinds.
  No new error type, no new mechanism, no behaviour change to the `[]`
  return.
- **Test-side** (the too-narrow skip): when the live search returns
  `[]`, consult `last_search_failure("boomplay")` and skip with the
  recorded kind. A clean `[]` (site answered, no matches) still fails —
  that is the markup-change / wrong-query signal, not unreachability.
- Not done: test not deleted, not `xfail`, no mocking of the live site
  (the two new tests are separate, mocked-leg pins; the live test stays
  live and skips when unreachable).

## What changed

`nomorals/media/sources.py` (+24/−1):

- `AudioSource._last_get_error` docstring: now also set by
  `BoomplaySource._session_fetch`.
- `BoomplaySource._session_fetch`: clears `_last_get_error` at entry
  (mirroring `_get`) and sets `(classify_failure(exc), url)` in its
  except, so a timeout/403/DNS failure is instance evidence instead of
  silence. Still never raises.
- `BoomplaySource.search`, browser leg: when the fetch returns empty
  and `_last_get_error` is set, `record_search_failure(self.name, kind,
  url)`; the except branch records `classify_failure(exc)` (mirroring
  `BaseScrapeSource.search`).
- `BoomplaySource.search`, plain-HTTP fallback leg: same two records
  (empty + error → record; except → record).

`tests/test_fix17_weaknesses.py` (+86/−0):

- `test_9_boomplay_search_live`: keeps the exception skip; adds the
  empty-result skip via `last_search_failure("boomplay")` (see above).
- Two new pins after the live test (definition order, so they cannot
  contaminate its memory read), each with a local
  `_boomplay_isolated_home` fixture (throwaway `NM_HOME` +
  `clear_failures()`, mirroring `test_gapfix_musicsweep.py`):
  - `test_9_boomplay_timeout_is_search_failure`: stubbed opener +
    `urlopen` raising `TimeoutError` → `search(...) == []` and
    `last_search_failure("boomplay") == "timeout"`.
  - `test_9_boomplay_clean_empty_search_stays_no_result`: both legs
    serve `<html></html>` → `search(...) == []` and
    `last_search_failure("boomplay") is None`.

## Verification

All runs inside the worktree with `PYTHONPATH=<worktree>`
(`nomorals.__file__` verified as the worktree copy; the shared venv's
editable install points at a different checkout). `TMPDIR` set to the
scratch dir (512 MB `/tmp` tmpfs).

### Before (base `4ccfd5fb`), 8 files, 205 tests

| file | tests |
|---|---|
| `tests/test_fix17_weaknesses.py` | 47 |
| `tests/test_agency_adapters_proactive.py` | 49 |
| `tests/test_agency_authority.py` | 19 |
| `tests/test_batchb_registry_identity.py` | 11 |
| `tests/test_layering.py` | 8 |
| `tests/test_world_prosperity.py` | 29 |
| `tests/test_slots_quickstart.py` | 17 |
| `tests/test_wager_integrity.py` | 25 |

**201 passed, 4 failed, 0 skipped.** Failures:

- `tests/test_fix17_weaknesses.py::test_9_boomplay_search_live`
- `tests/test_fix17_weaknesses.py::test_16_layering_green`
- `tests/test_layering.py::TestLayering::test_dynamic_imports_are_frozen`
- `tests/test_layering.py::TestLayering::test_no_upward_imports`

(The 5-file set matches slice 107: 130 passed / 4 failed of 134;
`world_prosperity` 29/0; `slots+wager` 42/0. Reproduced the Boomplay
failure on pristine base first: `AssertionError: browser-backed
Boomplay search must return candidates`, `assert []`.)

### After, same 8 files, 207 tests (+2 new)

**203 passed, 3 failed, 1 skipped.** Failures (failure-name diff):

- `tests/test_fix17_weaknesses.py::test_16_layering_green`
- `tests/test_layering.py::TestLayering::test_dynamic_imports_are_frozen`
- `tests/test_layering.py::TestLayering::test_no_upward_imports`

Exactly the Boomplay failure dropped; **zero new failures**. The one
skip is `test_9_boomplay_search_live` — reason:
`live Boomplay search unavailable: http_403`. A skip is not a pass and
is reported separately.

### Fail-on-base proof (clean-checkout control, no `git stash`)

`git archive 4ccfd5fb` extracted to `s108/base-tree/`, fixed test file
copied in (base production code confirmed: no `record_search_failure`
in the Boomplay section):

- `test_9_boomplay_timeout_is_search_failure`: **FAILS on base**
  (`assert None == 'timeout'`) → **passes after**.
- `test_9_boomplay_search_live` with a fresh `NM_HOME`: **FAILS on
  base** (`assert []`) → **SKIPS after** (`http_403`, recorded by its
  own search). (Without a fresh home the base run skipped on a stale
  entry from the earlier fixed-worktree run — see caveat below.)
- `test_9_boomplay_clean_empty_search_stays_no_result`: passes on base
  and after (control).

Probe after the fix: `last_search_failure('boomplay')` is now
`http_403` (was `None` at base).

### Reverse order

`tests/test_fix17_weaknesses.py` run with the 49 node IDs reversed:
**47 passed, 1 failed** (`test_16_layering_green`, pre-existing),
**1 skipped** (live Boomplay). Same outcome as forward order — no
order dependence. (Note: in reverse order the new failure pins run
before the live test; their isolated homes keep its memory read clean.)

### Coupled files (safety net for the production change)

`tests/test_audio_sources.py`, `tests/test_gapfix_musicsweep.py`,
`tests/test_gapfix_music_chain.py`, `tests/test_many_sources.py` —
**118 passed, 4 failed, 0 skipped, of 122, identical on base and
after** (same 4 failure names). The 4 are pre-existing
`test_gapfix_musicsweep.py` fallthrough failures
(`test_fallthrough_403_skips_sibling_soundcloud_copies`,
`test_fallthrough_skips_already_dead_url`,
`test_fallthrough_generic_error_does_not_skip_siblings`,
`test_fallthrough_wrong_file_is_remembered` — `runtime_media`
fallthrough + a `_verify(expected_title=…)` signature mismatch);
unrelated to this slice and untouched.

### Ruff on touched files

14 errors before → **14 after**, none on the new lines. All
pre-existing: `SIM102` + `W293` in `sources.py`; `I001`/`E741`/`F401`
in `test_fix17_weaknesses.py`. Untouched (out of scope).

### Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`s108/doctor-home`): **exit 0, first attempt, no retry needed.**
Doctor is a health report, not a boot — no "Devon: ready" is claimed.
It printed: NoMorals Core 0.1.0, profile `workstation`, fresh DB
(schema v0, latest v96, 96 pending, read-only), disk 92.5 GB free, ok.
Warnings: no LLM provider configured (scripted mock provider in use);
native accelerators (`vecsim`/`mlptrain`/`bpe`/`memextract`) not built,
pure-Python fallback; several reverse-engineering engines not
provisioned (on-demand: Temurin JDK, Ghidra, unblob, frida, gdb,
tshark/binwalk probe-only).

## Leftovers

- Unchanged from before (out of scope for this slice):
  `test_16_layering_green` / 81 upward-import violations / 6 dynamic
  imports; the 4 pre-existing musicsweep fallthrough failures; the 14
  pre-existing ruff findings.
- The live test still needs a reachable box to exercise its
  assertions: in this cell it skips (`http_403`). On the user's box it
  should pass; if it ever returns a clean `[]` there, it fails loudly
  instead of skipping — by design.
- Caveat — failure-memory staleness: the skip consults a 600 s TTL
  memory, so a Boomplay search failure recorded by another search in
  the same home within 10 minutes could make the live test skip even
  if its own search returned `[]` cleanly. This is the same staleness
  the resolver sweep already accepts, and the live test's own search
  records fresh evidence first; the only false-skip shape is a
  genuinely-empty "Burna Boy" result within 10 minutes of a real
  Boomplay failure. Demonstrated during verification (a stale
  `http_403` from an earlier run made the base-control live test skip
  until a fresh home was used).
- Egress flakiness noted: across probe runs the homepage/fallback legs
  alternated between HTTP 403 and `RemoteDisconnected`; both classify
  as failures and are now recorded rather than swallowed.
