# Caps sweep — slice 236: cluster F is not a verifier drift — it is the pandas env gap (refutation, no code change)

## What this slice did

Cluster F from slice 231's triage — the health-loop verifier
drift, ×1 — is **refuted as classified**. The evidence proves
there is no verifier drift, no stale pin, and no rig gap: the
mocked router's payloads are correct, the verifier judges them
correctly, and the test pin is correct. All four failing sources
(kraken, coinbase, stooq, yahoo_metals) fail for one reason only:
**pandas is not installed in this cell**, and every one of the
four health-loop probes goes through the pandas OHLC frame path
(`_frame` → `_pd()`, `nomorals/integrations/market_data.py:907`).
Cluster F is the pandas env gap — the same root cause as cluster
C #12/#13 — not a distinct drift. No install is allowed, no test
loosening is allowed, and the only production-side route around
the missing pandas would make the health loop lie, so there is
**no in-scope fix that flips the test**. This slice delivers the
diagnosis, the proof, and the reclassification — a refutation
delivery in the slices 213/217/227/228/230/234 pattern — with no
production or test file touched. The commerce organ therefore
stays at **298:293/5/0**; the expected 298:294/4/0 does not
happen, and the reason is documented below rather than worked
around.

Worktree `~/workspace/nomorals-2.0-gc-s236`, base `ec237c91`
(slice 235 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s236/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before diagnosing)

Target:
`tests/test_pass91_price_sources_open.py::test_health_loop_probes_keyless_with_real_fetches_only`
— reproduced alone on base:

```
    def test_health_loop_probes_keyless_with_real_fetches_only():
        with mock.patch.object(md, "_fetch", side_effect=_fresh_router):
            summary = md.verify_price_sources()
        assert summary["checked"] == len(md.SOURCES), summary
>       assert summary["verified_live"] == len(md.SOURCES), summary
E       AssertionError: {..., 'checked': 11, ...}
E       assert 7 == 11
```

Per-source verdicts under the mocked router (probe
`probe_health.py`, slice-231 probe re-pointed at this worktree,
worktree `nomorals.__file__` asserted):

| source | verdict | source | verdict |
|---|---|---|---|
| binance | verified-live | frankfurter | verified-live |
| coingecko | verified-live | gold_api | verified-live |
| yahoo | verified-live | open_er_api | verified-live |
| ecb | verified-live | **kraken** | **unverifiable** |
| | | **coinbase** | **unverifiable** |
| | | **stooq** | **unverifiable** |
| | | **yahoo_metals** | **unverifiable** |

`checked` is 11 and `skipped_keyed` is exactly
{alphavantage, twelvedata, finnhub} — the loop itself runs fine;
only the four verdicts are wrong-side.

## Diagnosis — the mechanism, proved by two probes

### Probe 1: what the four probes actually raise (`probe_diag.py`)

Each of the four failing probes raises the same exception before
it ever judges a payload:

```
kraken:       RAISED MarketDataError: pandas is required for OHLC bars: pip install pandas
                -> classify: kind='failure' error_class='site_error'
coinbase:     RAISED MarketDataError: pandas is required for OHLC bars: pip install pandas
                -> classify: kind='failure' error_class='site_error'
stooq:        RAISED MarketDataError: pandas is required for OHLC bars: pip install pandas
                -> classify: kind='failure' error_class='site_error'
yahoo_metals: RAISED MarketDataError: pandas is required for OHLC bars: pip install pandas
                -> classify: kind='failure' error_class='site_error'
binance: OK ts=... tf=''      yahoo: OK ts=... tf=''      gold_api: OK ts=... tf=''
```

The chain, read from the code:

1. The four probes are the only OHLC-frame probes in
   `_price_probes()` (`market_data.py:2243`): `_kraken` →
   `_kraken_ohlc` → `_frame`, `_coinbase` → `_coinbase_candles`
   → `_frame`, `_stooq` → `_stooq_csv` → `_frame` (and
   `_stooq_csv` calls `_pd()` before parsing at all),
   `_yahoo_metals` → `_yahoo_metal_ohlc` → `_frame`. The seven
   passing probes are all JSON quote paths that never touch
   `_frame`.
2. `_frame` (`market_data.py:916`) calls `_pd()`
   (`market_data.py:907`), which raises `MarketDataError("pandas
   is required for OHLC bars: pip install pandas")` on the
   `ImportError`. In this cell `import pandas` is a
   `ModuleNotFoundError` (`pip list` shows numpy 2.5.5, no
   pandas, no matplotlib, no cryptography).
3. `verify_price_sources` (`market_data.py:2333`) catches the
   probe exception, `_classify_fetch_error` finds no `_NO_DATA`
   pattern in "pandas is required…" (it is not a "no data"
   message) and returns `("failure", "site_error")`, and
   `record_quote_outcome(src, "failure", …)` → `_apply_streak_status`
   on an untouched source sets status `unverifiable`
   (`market_data.py:285-298`).

So the `unverifiable` verdicts are produced by the missing
pandas, not by any payload shape the verifier rejects.

### Probe 2: the router payloads are correct (`probe_payloads.py`)

Replaying each fetcher's parse steps exactly, stopping before
`_frame`, the mocked payloads all parse into well-formed rows
whose newest bar is fresh by the loop's own cadence:

```
kraken:       rows=[[1797855572000, '60000', '60100', '59900', '60050', '1.5']]
              ts age 0.0s, stale_after 10800.0 (1h) -> fresh
coinbase:     rows=[[1797855572000, 60000, 60100, 59900, 60050, 1.5]]
              ts age 0.0s, stale_after 10800.0 (1h) -> fresh
stooq:        raw=['Date,Open,High,Low,Close,Volume',
                   '2026-12-21,230.1,232.5,229.8,231.9,45000000']
              date age 12.33h, stale_after 432000.0 (1d) -> fresh
yahoo_metals: rows=[[1797855572000, 320.0, 322.0, 319.0, 329.51, 1000]]
              ts age 0.0s, stale_after 432000.0 (1d) -> fresh
```

With pandas installed, all four probes return a fresh timestamp
and `record_quote_outcome(src, "fresh", …)` sets
`verified-live` — the test would pass. The mock is right, the
verifier is right, the pin (all 11 verified-live) is right.

### Classification

Slice 231's triage ("the router payloads no longer satisfy the
verifier for those four. Stale mock vs production validation")
is **refuted**: no payload is unsatisfying and no validation
changed. The failure is the pandas env gap, identical in kind
to cluster C #12/#13 (`test_ohlcv_outcomes_record_per_attempt`
and `test_stale_ohlcv_bars_are_recorded_stale` fail with the
same `pandas is required for OHLC bars` error from the same
`_frame` gate). Cluster F collapses into cluster C: the pandas
env gap is ×3 in the commerce organ, not ×2 plus a separate
drift.

### Why there is no fix in this slice

Three routes were considered; none is available inside the
slice's rules:

1. **Install pandas** — forbidden by the slice guards (no
   installs, same as matplotlib/cryptography).
2. **Loosen the test** — forbidden by the task: no dropping the
   four sources, no `in (…, "unverifiable")` widening; the pin
   stays at full strength for all 11 sources. The pin is also
   *correct* — on a box with pandas it passes — so loosening it
   would pin a wrong expectation.
3. **Re-shape the four probes to quote paths that dodge
   `_frame`** — rejected at cause, not merely out of scope.
   The health loop's `verified-live` for an OHLC source means
   its OHLC fetch works and is fresh. A quote-shaped probe
   would report `verified-live` in a cell where every real
   OHLC fetch for the same source raises "pandas is required"
   — the loop would lie about the sources it exists to judge —
   and on a pandas box it would stop verifying the OHLC path
   the real quote flow uses. It is also weaker than it looks:
   kraken and coinbase have no quote cadence in
   `_QUOTE_STALE_AFTER_S` (`market_data.py:682`: both `None`),
   so a quote probe would return freshness `unknown` →
   kind `served` → `verified-live` with no freshness verdict
   at all. Routing around a missing dependency by weakening
   what the probe verifies is fixing the symptom, and it would
   leave the organ claiming four sources live while their
   real fetches fail in the same cell — inconsistent with #12/#13
   staying failed as env gaps.

The honest verdict in this cell is the one the loop already
gives: without pandas these four sources cannot serve OHLC
bars, so they are `unverifiable` here. The fix for this test
is the environment (pandas installed), which this slice may
not change; it is recorded as a leftover, now correctly
classified under cluster C.

## Fix

**None — no file changed.** No production file and no test file
was touched: there is no wrong side in the code or the test to
fix at cause, and every route that would flip the test in this
cell is either forbidden (install, loosening) or dishonest
(probe weakening). `git status --short` shows only this doc as
untracked before the commit.

## Negative control

There is no fix to control against, so the standard
restore-base-blob control is vacuous here — and the control
that matters is already in hand: the target fails on pristine
base with the identical symptom in every run of this slice
(before alone, file-full before, commerce before, and all
three after-runs — `assert 7 == 11` each time, same summary,
same four sources). Nothing was modified, so there is no base
blob to restore and no diff to re-derive; the before-runs ARE
the control, and the after-runs reproduce them exactly.

## Before / after

### Target test (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_health_loop_probes_keyless_with_real_fetches_only` | **0 / 1** (`assert 7 == 11`) | **0 / 1** (`assert 7 == 11`) | **0 / 1** (`assert 7 == 11`) | **0 / 1** (`assert 7 == 11`) |

No flip — expected: this slice refutes the classification
rather than changing code. The identical symptom in all four
runs is the point: the diagnosis is stable, and nothing in the
slice moved the test in either direction.

### Touched file in full

No file was touched. The target's file, for the sibling check
the task requires:

| File | before | after |
|---|---|---|
| `tests/test_pass91_price_sources_open.py` (24 tests) | 21 / 3 | **21 / 3 — identical** |

The 3 failures are the same in both runs: the target plus the
two pandas env gaps (`test_ohlcv_outcomes_record_per_attempt`,
`test_stale_ohlcv_bars_are_recorded_stale`). The sibling
health-loop test `test_health_loop_dead_fetcher_stands_providers_down`
passes, and the scheduler-job test that shares `_fresh_router`
(`test_existing_health_job_covers_price_sources`) passes — no
sibling verifier drift exists in this file.

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 298 | **298** |
| passed / failed / skipped | 293 / 5 / 0 (+0 errors) | **293 / 5 / 0 (+0 errors)** |
| failure-set diff | — | **empty — no test flipped in either direction** |

The before run reproduces slice 235's after-set exactly
(298:293/5/0, failset identical). The first before-attempt was
killed by a runtime restart mid-run (partial
`commerce_commerce_before.txt` kept as
`commerce_before_attempt1_partial.txt`); the set was re-run
whole from scratch once, per the guard, and the numbers above
are from that complete re-run. The expected 298:294/4/0 does
not occur: the target does not flip, because the fix it needs
is pandas in the environment, not a code change.

### Social organ tests (49 files, slice-165 definition)

| | slice 235 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 235's after set** (diff empty) | **identical to plain after** and to slice 235's isolated after set (diff empty) |

Plain run: ~18m18s, single attempt, completed cleanly.
Isolated run: ~18m45s, single attempt, completed cleanly.
No test flips in either direction — expected: this slice touches
no production code and no social-set file.

### Neighbours — standard 9-file set (250 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | after plain | after isolated |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` | same |

No live-test flake on either run this slice (slice 227's
`archive.org` flake did not recur).

### Adjacent find, re-recorded

`tests/test_play_delivery_contract.py` alone: **19 collected,
13 passed / 6 failed / 0** — the same 6 failures slices 233–235
recorded, failset identical to slice 234's (verified by a real
diff of the failset-extractor output). 2 of the 6 are the same
cluster-A stale plain-header pin
(`test_namesake_skipped_real_match_sent`,
`test_template_filename_replaced_by_real_identity`); the other
4 are unrelated. Untouched, left for a later slice.

## Ruff on the touched file

No file was touched, so there is no base-blob vs after
comparison to run — nothing to compare. No new ruff finding
from this slice (there is no change at all).

## Clock ratchet

No clock reads added or removed — nothing was changed at all —
so `tests/test_no_direct_clock.py` needs no re-pin and was not
re-pinned. Its state: **2/2 at base and after** (slice 229
closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s236/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s236/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s236/tmp`.

- Exit code: **0**, single attempt, ~226 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–235. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s236/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` / `~/.config/nomorals` were
snapshotted before the work (8,703 files) and after all plain runs.
The plain pytest runs leaked 6 test files into the real home — the
usual failure telemetry `~/.nomorals/failures/museum.json` and five
generated voice intros
`~/.nomorals/social/voice_intros/prof_*.wav`. Per the slice-57
lesson, all 6 were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s236/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

No regen was required: no `.py` file was added or removed and
no test was added or removed, so no count moves.
`tests/test_stale_numbers.py` is **7/7 at base and after**
(verified in the combined stale+ratchet runs, 9/9 each side) —
it never failed in this slice.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**5 failures, 0 errors**): camel ×1 (chart-deterministic
  env gap — matplotlib missing, no installs), matplotlib ×1
  (env gap), pass91 ×3 — **all three now classified as the
  pandas env gap** (pandas ×2 as triaged, plus the health-loop
  test reclassified here from "verifier drift" to the same
  pandas gap). Cluster F is closed as a classification, not as
  a fix: the test flips only when pandas is installed in the
  cell, which this slice may not do. The largest remaining
  fixable item is therefore none of the commerce five in this
  cell — all five are env gaps (matplotlib ×2, pandas ×3).
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Adjacent, outside both organs:
  `tests/test_play_delivery_contract.py` fails **6 of 19 alone**
  (re-run this slice; failset identical to slice 234's). 2 of
  the 6 are the same cluster-A stale plain-header pin, the
  other 4 are unrelated.
- No sibling verifier drift was left unfixed: the pass91 file
  in full shows the only other failures are the two pandas env
  gaps, and the dead-fetcher sibling plus the shared-router
  scheduler-job test both pass.

## Files changed

- `docs/CAPS_SWEEP_SLICE236.md` — this doc (the only file
  changed; no production or test file touched).
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s236/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after — incl. the
  runtime-restart-killed first before-attempt, kept as
  `commerce_before_attempt1_partial.txt` — + target
  before/after ×3 + pass91 file before/after + stale/ratchet
  base/after + social plain + isolated + neighbours plain +
  isolated + play-delivery-contract `.txt/.xml`,
  `*_failset.txt` files), `doctor.log` (exit 0, 14 ✓ / 8 ✗),
  `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_neighbours_after_iso/` +
  `iso_nmhome_n9_neighbours_after_iso/`
  (neighbours isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `probe_health.py` / `probe_health.txt` (per-source verdicts),
  `probe_diag.py` / `probe_diag.txt` (what the four probes
  raise + classification), `probe_payloads.py` /
  `probe_payloads.txt` (router payloads parse fresh),
  `tmp/` (pytest TMPDIR).
