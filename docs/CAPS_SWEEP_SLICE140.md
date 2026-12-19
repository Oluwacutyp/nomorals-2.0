# Caps sweep — slice 140: the layering timeout (300 s → 600 s + env knob)

## What this slice did

`test_16_layering_green` shells out to run `tests/test_layering.py`
and expects it green — but with a 300 s subprocess timeout, while
the layering file itself takes ~330–385 s. The test died with
`subprocess.TimeoutExpired` instead of reporting a verdict. Slices
137–139 all proved this is pre-existing at base; this slice fixes
the timeout so the test reports its REAL verdict instead of timing
out. The timeout goes 300 s → **600 s**, with an env override
`NM_LAYERING_SUBPROCESS_TIMEOUT_S` following the codebase's
`NM_*_TIMEOUT_S` convention. No assertions were weakened, nothing
was skipped, and the 6 dynamic imports are untouched (a separate
slice).

The expected outcome is exactly what happened: `test_16` now runs
to completion and FAILS with a real `AssertionError` naming the 6
dynamic imports. This slice makes the test honest; it does not make
it green.

Worktree `~/workspace/nomorals-2.0-gc-s140`, base `599a6b75` (slice
139 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s140/tmp`.

## Method

1. Located the timeout: `tests/test_fix17_weaknesses.py:1364`,
   `timeout=300` in `test_16_layering_green`, the only subprocess
   timeout in that file. The subprocess runs
   `[sys.executable, "-m", "pytest", "tests/test_layering.py", "-q"]`
   and asserts `returncode == 0`.
2. Measured the layering file's actual runtime at base (see below):
   340 s this slice (337.8 s pytest time), 329 s at slice 138,
   384 s at slice 139 — worst observed **384 s**.
3. Checked for a cheap, safe, behaviour-preserving speedup: the
   slowest-10 durations are spread evenly, 25.9–28.9 s each, across
   ~25 composition-pin tests — each one pays the real first-import
   cost of a heavy module family, plus the two full-tree AST scans
   (`test_no_upward_imports` 26.1 s, `test_missing_imports_are_frozen`
   25.9 s). There is no single bottleneck to remove and no
   behaviour-preserving shortcut; restructuring the pin tests to
   share imports is a different, riskier slice. Rejected on evidence.
4. Checked the timeout-knob convention before inventing one: the
   codebase already uses `NM_*_TIMEOUT_S` env vars
   (`NM_AUDIO_SUBPROCESS_TIMEOUT_S`, `NM_MEDIA_EDIT_FFMPEG_TIMEOUT_S`,
   `NM_SEARCH_PROBE_TIMEOUT_S`, `NM_TRIGGER_URL_TIMEOUT_MAX_S`) read
   as `float(os.environ.get(name, "") or default)` with a
   `ValueError` → default fallback (the `_env_float` shape in
   `nomorals/scheduler/scheduler.py:149`, also
   `nomorals/browser/takeover.py:126`,
   `nomorals/tools/media_pipeline.py:74`). The new knob follows
   that shape exactly. Splitting the subprocess was rejected: the
   test's point is the whole file green in one run.

## Decision, with evidence

| Option | Evidence | Verdict |
|---|---|---|
| Raise timeout to 600 s + env knob | Worst observed layering runtime 384 s (s139); this slice 340 s. 600 s leaves ~216 s headroom over the worst (1.56×), ~260 s over this run (1.76×), and still bounds a genuinely hung subprocess at 10 min. | **Accepted.** |
| Speed the layering file up | Slowest-10 spread 25.9–28.9 s across ~25 pin tests; no single bottleneck, cost is real import work + two full-tree AST scans. No cheap safe speedup exists. | Rejected. |
| Split the subprocess | Would change what the test asserts (whole file green in one run). | Rejected. |
| Weaken/skip the test, touch the 6 dynamic imports | Explicitly out of scope for this slice. | Not done. |

## What changed

| File | Change |
|---|---|
| `tests/test_fix17_weaknesses.py` | `LAYERING_SUBPROCESS_TIMEOUT_S = 600.0` + `_layering_subprocess_timeout()` (env `NM_LAYERING_SUBPROCESS_TIMEOUT_S`, bad value → default); `test_16_layering_green` uses it instead of the hardcoded `300`. New `test_16_layering_timeout_knob` (1 test, passes — see below). |
| `docs/CAPS_SWEEP_SLICE140.md` | This doc. |

No production code touched, no assertions weakened, no pin changed,
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`test_16_layering_timeout_knob` proves the knob four ways: default
is 600.0 with the env var unset; the env var overrides it (`"120"`
→ 120.0); a non-numeric value falls back to the default; and the
knob is actually honoured by `test_16` — with it set to `"2"` the
layering suite (which needs ~340 s) dies with
`subprocess.TimeoutExpired` in ~2 s instead of running to
completion. It is not a test that merely asserts "timeout value is
X": the last leg proves the subprocess timeout is really driven by
the knob.

**Fail-on-base.** The knob test is new, so it cannot pass on base:
the base file has only the hardcoded `timeout=300` (line 1364) and
no `NM_LAYERING_SUBPROCESS_TIMEOUT_S`. Proven behaviourally in the
pristine base extraction (`~/workspace/cap-sweep-scratch/s140/base-wt`,
via `git archive` at `599a6b75`): with the env var set to `"2"`,
base `test_16` was still running at 120 s and had to be killed by
an outer timeout (`knob_base.txt`, exit 124) — the knob is ignored
on base, while after the fix the same env var raises
`TimeoutExpired` in ~2 s. (One honest nuance from the first attempt:
copying the whole after-version test file into the base extraction
also copies the fix, so that run passed on base in 5 s and proved
nothing; the valid proof is the pristine-base run above.)

## Before / after

### `test_16_layering_green` alone

| | before (base `599a6b75`) | after |
|---|---|---|
| result | FAIL — `subprocess.TimeoutExpired` (300 s) | FAIL — **`AssertionError` (real verdict)** |
| elapsed | 302 s (301.5 s pytest) | **339 s** (338.0 s pytest) |
| what it reports | nothing — killed mid-suite | the layering subprocess's real output: `1 failed, 33 passed`, the 1 failure being `test_dynamic_imports_are_frozen` with the identical 6 dynamic imports (`characters/store.py`, `finance/standalone.py`, `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`, `visuals/standalone.py`) |

### `tests/test_layering.py` (34 tests)

| | before | after |
|---|---|---|
| passed / failed | 33 / 1 | **33 / 1 — identical** |
| failure | `test_dynamic_imports_are_frozen` | **identical name** |
| elapsed | 340 s (337.8 s pytest) | 336 s (335.8 s pytest) |

The layering file itself is untouched, so its numbers do not move —
as they should not.

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 247 | 248 (+1 new knob test) |
| passed / failed / skipped | 244 / 2 / 1 | **245 / 2 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_16_layering_green` (TimeoutExpired) | `test_dynamic_imports_are_frozen`, `test_16_layering_green` — **same names, but `test_16` now fails with `AssertionError`, not a timeout** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 719 s | 772 s (test_16 now runs the full ~340 s suite instead of dying at 300 s) |

Zero occurrences of `TimeoutExpired` in the after-run log. No new
failure was introduced — and no slots flake appeared in either run
this slice.

**Restart note (slice-124 handling).** The first neighbours
after-run was killed mid-run by a service restart: no pytest
process survived, the log stopped after the layering file's dots,
no XML was written. The worktree was verified intact afterwards
(`git status` showed only the intended edit, still at base
`599a6b75`), the whole neighbours after-run was re-run from scratch
(attempt 2: 248 tests, 245/2/1, 772 s), and both attempts are
reported here — the killed attempt contributed no numbers.

### Own test file of the touched code

`test_fix17_weaknesses.py` (before numbers taken from the neighbour
before-run XML, per-file):

| | before | after |
|---|---|---|
| collected | 49 | 50 (+1 new knob test) |
| passed / failed / skipped | 47 / 1 / 1 | **48 / 1 / 1** |
| failure | `test_16_layering_green` (TimeoutExpired) | `test_16_layering_green` — **now `AssertionError`** |
| skipped | `test_9_boomplay_search_live` | **identical name** |
| elapsed | — (inside the 719 s neighbour run) | 346 s (344.6 s pytest) |

The new knob test passes after in 4 s (`knob_after.txt` /
`knob_after.xml`, 1 passed).

### Ruff on touched files

- Before (`tests/test_fix17_weaknesses.py`, base): **12 errors** —
  I001 ×7, E741 ×4, F401 ×1 (`ruff_before.txt`).
- After (same file): **12 errors — identical codes**
  (`ruff_after.txt`, diff of code counts empty). No new ruff error
  was introduced; the pre-existing ones were left alone.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s140/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s140/tmp`.

- Exit code: **0**, single attempt, 259 s (~4.3 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–139.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s140/doctor.log`.

## Leftovers

### Remaining: `test_16_layering_green` still fails — honestly now

It fails with a real `AssertionError` because the layering file is
green except for `test_dynamic_imports_are_frozen` (the same 6
dynamic imports as at base). That item is a separate slice; once it
is repaired, `test_16` should go green under the new 600 s timeout
with ~260 s of headroom.

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
  It is now the only failure in `tests/test_layering.py`, and the
  only thing standing between `test_16` and green.
- The layering file still takes ~340 s. The 600 s timeout has
  ~216 s of headroom over the worst observed run (384 s, slice 139),
  but if the file keeps growing ~10 s per slice it will need
  revisiting in ~20 slices — or a real speedup of the pin tests
  (shared imports) in a slice of its own. The env knob
  (`NM_LAYERING_SUBPROCESS_TIMEOUT_S`) lets a slower box raise it
  without an edit.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of this slice. (This slice's 1 new test widens the gap by 1, as
  slices 112–139's tests did by 1–2 each.)

## Files changed

- `tests/test_fix17_weaknesses.py` — 600 s default timeout + env
  knob + new knob test (44 insertions, 1 deletion).
- `docs/CAPS_SWEEP_SLICE140.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s140/` —
  `test16_alone_base.txt` / `.xml` (TimeoutExpired, 302 s),
  `layering_before.txt` / `.xml` (34: 33/1, 340 s),
  `neighbours_before.txt` / `.xml` (247: 244/2/1, 719 s),
  `knob_after.txt` / `.xml` (1 passed, 4 s),
  `test16_alone_after.txt` / `.xml` (AssertionError, 339 s),
  `layering_after.txt` / `.xml` (34: 33/1, 336 s),
  `fix17_after.txt` / `.xml` (50: 48/1/1, 346 s),
  `neighbours_after.txt` / `.xml` (248: 245/2/1, 772 s; attempt 1
  killed by a service restart mid-run, re-run whole as attempt 2),
  `knob_base.txt` (base ignores the env knob: still running at
  120 s, outer timeout exit 124),
  `base-wt/` (pristine-base extraction at `599a6b75` via
  `git archive`, used for the fail-on-base proof),
  `ruff_before.txt` / `ruff_after.txt` (12 errors, identical codes),
  `doctor.log` (exit 0, single attempt, 259 s), `nm_home/` (fresh
  doctor home), `baseline.sh` / `baseline.log` / `verify.sh` /
  `verify.log` / `neighbours_after.sh` / `neighbours_after.log`
  (run drivers; the first `baseline.sh` attempt failed on a missing
  `/usr/bin/time` and was rewritten with shell timing — no test
  numbers came from it).
