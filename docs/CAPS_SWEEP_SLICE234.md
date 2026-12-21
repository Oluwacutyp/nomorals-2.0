# Caps sweep — slice 234: render flat and single-point PIL charts instead of dividing by zero

## What this slice did

Fixes commerce cluster D from slice 231's triage — the PIL
flat-series `ZeroDivisionError` production bug, the next fixable
commerce item after slices 232–233 closed clusters B and A/G.
A flat series (every point the same price) or a single-point
series made `_render_chart_pil` divide by zero, and `chart_for`
swallowed the error into `None`, so the chart came back as no
chart at all. The fix is at cause in the y-scale span: when the
padded span recomputes to 0, the axis is padded symmetrically
around the level instead, so the flat line renders mid-chart.
The swallow in `chart_for` is narrowed at the same time — it
now catches only renderer-unavailable / empty-output / IO
failures, so a code bug can never again hide behind `None`.
Two pins (flat series, single point) prove the render at full
strength and fail on base. No other queue item touched.

Worktree `~/workspace/nomorals-2.0-gc-s234`, base `2722d090`
(slice 233 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run). `TMPDIR=~/workspace/cap-sweep-scratch/s234/tmp`. All probes
and pytest runs used the worktree `PYTHONPATH`; plain runs used the
real home (leaks moved, not deleted — see Real-home note), isolated
runs used scratch `HOME`/`NM_HOME`.

## The defect (verified on pristine base before fixing)

Target: `tests/test_gapfix_camel.py::test_chart_true_start_date_not_watch_date`
— reproduced alone on base:

```
chart = store.chart_for(w.id)
>       assert chart.started_at == "2026-10-19"
E       AttributeError: 'NoneType' object has no attribute 'started_at'
```

The test plants exactly one observation (one point at 100000
minor, five days after the watch was created). In this cell
matplotlib is absent, so `render_price_chart` falls through to
the PIL rung. Probe `probe_chart.py` (worktree
`nomorals.__file__` asserted) proves the mechanism:

```
flat 3-point: ZeroDivisionError: division by zero
single-point: ZeroDivisionError: division by zero
chart_for single-point watch: None
```

The span padding in `_render_chart_pil`
(`nomorals/commerce/price_history.py:683-686`, base):

```python
span = max(hi - lo, 1)
lo -= int(span * 0.05)
hi += int(span * 0.05)
span = hi - lo
```

A flat series has `hi - lo == 0`, so `span` starts at 1, the
5% pad `int(1 * 0.05)` int-truncates to 0, `lo`/`hi` do not
move, and the recomputed `span` is 0. `_y` then divides by
zero (`price_history.py:692`, base: `plot_h * (minor - lo) /
span`). A single-point series is the same shape with one point.

The swallow site is `chart_for` (`price_history.py:1091`,
base):

```python
except Exception:  # noqa: BLE001 - a failed chart is None
    _log.debug("price chart failed", exc_info=True)
    return None
```

It hid the `ZeroDivisionError` and returned `None`, which is
what the test tripped over — the chart silently became no
chart. The only production caller is
`nomorals/agents/partner/runtime.py:10081`
(`_price_history_reply`): it handles `None` explicitly (`if
chart is not None` before writing/sending the media, empty
`chart_path` otherwise) and the call sits inside
`_price_watch_hook`'s outer `try` ("the hook must never eat
chat", logs and returns `None` on any raise) — so a surfaced
render bug is logged, not fatal. The test callers assert
non-`None`.

Same-pattern check: `grep -n "span"` over
`nomorals/commerce/price_history.py` finds the padding
computation only in `_render_chart_pil` (lines 683-686, 692,
698 at base). `_render_chart_matplotlib` does no manual span
arithmetic — matplotlib autoscale owns its limits — so there
is no second helper with the same defect in this module, and
nothing else to fix here. (The matplotlib rung's flat-series
behaviour is matplotlib's own; it is untestable in this cell
because matplotlib is not installed, and it is not this
slice's defect.)

## Fix

Two files, 76 insertions / 1 deletion (plus census re-pins).

`nomorals/commerce/price_history.py` (+21/−1, production):

- **The span floor** (`_render_chart_pil`, lines 687-699): after
  the existing pad, if the recomputed span is 0, pad
  symmetrically around the level — `pad = max(1, int(abs(hi) *
  0.05))`, `lo -= pad`, `hi += pad`, `span = hi - lo`. A
  $1,000 flat line gets ±$50 of axis and renders mid-chart;
  a 50-minor flat line gets ±2 minor; a flat-at-zero series
  gets ±1 minor (and `_fmt_minor` formats negatives fine, so
  the axis labels stay sane). Only a flat series reaches the
  branch: any non-zero `hi - lo` survives the pad above with
  `span > 0`, so varied series render byte-identically to
  before — the fix changes no existing chart. The 5%-of-level
  pad mirrors the existing 5% pad's proportion; the `max(1,
  …)` floor is the only hard floor and it floors a *span*,
  not a behaviour — there is no cap here.
- **The swallow, narrowed** (`chart_for`, line 1106):
  `except Exception` → `except (ImportError, ValueError,
  OSError)`. A renderer that is unavailable, an empty render,
  or an IO failure still yields `None` — the documented
  contract, which the runtime caller handles explicitly.
  Anything else is a code bug and now surfaces instead of
  silently dropping the chart. `ZeroDivisionError` is
  deliberately not in the tuple: after the cause fix it cannot
  occur from the span, and if it ever did it must fail loudly
  in tests rather than hide behind `None` again.

`tests/test_gapfix_camel.py` (+55, the test file):

- New `test_chart_flat_series_renders` (line 371): three
  points, all 100000 minor, PIL rung forced by monkeypatching
  `_render_chart_matplotlib` to raise `ImportError` (the
  `test_chart_pil_fallback` shape, so the pin is hermetic
  whether or not matplotlib is installed). Asserts chart is
  not `None`, rung `pil`, series `["amazon"]`, `n_points` 3,
  `started_at` `"2026-10-09"`, PNG 1000×600, and the flat line
  is really drawn (`_colour_present` for `#1f77b4`).
- New `test_chart_single_point_renders` (line 400): one point
  at 100000 minor, same shape — not `None`, rung `pil`,
  `n_points` 1, `started_at` `"2026-10-14"`, PNG 1000×600,
  the single dot drawn in the series colour.
- No `time.time()` / `datetime.now()` calls anywhere in the
  new code, so the clock ratchet needs no re-pin.

Not done: the swallow was not deleted (the fix makes the
chart render; the narrowed swallow still covers genuine
renderer failures), no test was loosened, and no other
commerce cluster was touched.

## Before / after

### Target tests (alone)

| | before (alone) | after run 1 | after run 2 | after run 3 |
|---|---|---|---|---|
| `test_chart_true_start_date_not_watch_date` | **0 / 1** (`AttributeError: 'NoneType' … 'started_at'`) | **1 / 1** | **1 / 1** | **1 / 1** |
| new `test_chart_flat_series_renders` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |
| new `test_chart_single_point_renders` | — (did not exist) | **1 / 1** | **1 / 1** | **1 / 1** |

(Three tests per after-run; all three runs 3/3.)

Negative control, three stages (no stash; base blobs via
`git show 2722d090:…`, fixed files restored from scratch
copies, `git diff --stat` back to exactly the fix):

- **Stage (a)** — both files at base: the target fails again
  with the identical symptom (`AttributeError: 'NoneType'
  object has no attribute 'started_at'`).
- **Stage (b)** — fixed test file + base `price_history.py`:
  all three fail — the target with the identical
  `AttributeError`, both new pins with `assert None is not
  None` — proving the production fix is load-bearing for the
  target and the pins.
- **Stage (c)** — both files fixed: 3/3.

The probe re-run after the fix (`probe_chart_after.txt`):
flat 3-point renders `rung=pil n=3 size=1000x600`,
single-point renders `rung=pil n=1 size=1000x600`, and
`chart_for` on a single-point watch returns a `ChartResult`
(not `None`).

### Touched files in full

| File | before | after |
|---|---|---|
| `tests/test_gapfix_camel.py` (36 → 38 tests, +2 pins) | 33 / 3 | **36 / 2** |
| `tests/test_gapfix_music_engine.py` (27 tests — the chart module's other test file; `TestChartFonts` + the shared chart imports) | 26 / 1 | **26 / 1 (unchanged)** |

The 2 remaining in the camel file are the triage leftovers
(chart-deterministic env gap, ensure_job stale pin). The 1
remaining in the music file is the matplotlib env gap. No
other chart test moved: `test_chart_renders_planted_series`
and `test_chart_pil_fallback` pass before and after, and the
varied-series renders are unchanged by construction (the new
branch only fires when the span is 0).

### Commerce organ tests (13 files + guard, slice 194/195 list)

| | before (plain) | after (plain) |
|---|---|---|
| collected | 296 | **298** (+2 new pins) |
| passed / failed / skipped | 289 / 7 / 0 (+0 errors) | **292 / 6 / 0 (+0 errors)** |
| failure-set diff | — | **exactly `test_chart_true_start_date_not_watch_date`, fail → pass; no other flip** |

The before run reproduces slice 233's after-set exactly
(296:289/7/0, failset identical apart from the header path).
292 = 289 + 1 flipped + 2 new; 6 = 7 − 1. The 6 remaining
failures are the triage leftovers, unchanged: camel ×2,
matplotlib ×1, pass91 ×3 (pandas ×2, health-loop drift ×1).

### Social organ tests (49 files, slice-165 definition)

| | slice 233 after (plain / isolated) | after plain | after isolated |
|---|---|---|---|
| collected | 1038 | 1038 | 1038 |
| passed / failed / skipped | 1035 / 2 / 1 (+0 errors) | **1035 / 2 / 1 (+0 errors)** | **1035 / 2 / 1 (+0 errors)** |
| failure set | G ×2 (`cryptography` missing) | **identical to slice 233's after set** (diff empty apart from the failset header path) | **identical to plain after** and to slice 233's isolated after set |

Plain run: ~18m, single attempt, completed cleanly.
Isolated run: ~21m, single attempt, completed cleanly.
No test flips in either direction — expected: this slice's
production change touches only the PIL chart renderer, and
no social-set file is touched.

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
13 passed / 6 failed / 0** — the same 6 failures slice 233
recorded, failset identical (verified by a real diff of the
failset extractor output, 6 lines each). 2 of the 6 are the
same cluster-A stale plain-header pin
(`test_namesake_skipped_real_match_sent`,
`test_template_filename_replaced_by_real_identity`); the
other 4 are unrelated. Untouched, left for a later slice.

## Ruff on the touched files

Base blobs vs after (base read via `--stdin-filename` so the
test-file import rules apply; ruff run from inside the
worktree, `/home/hatch/.venv-s10/bin/ruff`):

| file | base | after |
|---|---|---|
| `nomorals/commerce/price_history.py` | 1 pre-existing finding (I001 import sort, line 39) | **same 1, identical** |
| `tests/test_gapfix_camel.py` | clean | **clean** |

No new ruff finding from this slice.

## Clock ratchet

No clock reads added or removed — the fix re-pads a span and
narrows an except clause; the new tests use the frozen-clock
fixture — so `tests/test_no_direct_clock.py` needs no re-pin
and was not re-pinned. Its state: **2/2 at base and after**
(slice 229 closed the drift; pinned total unchanged).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`/home/hatch/workspace/cap-sweep-scratch/s234/nm_home_doctor`,
absolute paths; `HOME` also isolated to
`.../s234/doctor_home`), run from inside the worktree with
`PYTHONPATH` pointed at the worktree and
`TMPDIR=.../s234/tmp`.

- Exit code: **0**, single attempt, ~271 s, captured directly
  from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  the no-LLM-provider warning (scripted mock provider) and the
  native-libs-not-built notes (pure-Python fallbacks).
- Section tallies: **14 ✓ / 8 ✗** — the same shape as slices
  109–123 and slices 160–233. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s234/doctor.log`.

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
`~/workspace/cap-sweep-scratch/s234/realhome_leaked/`. Final diff
vs the before snapshot: nothing — the real home is exactly as it
was.

## Census

Regen was required: the fix adds 2 test functions and a net +45
non-blank, non-comment lines, so
`tests/test_stale_numbers.py` failed at the first after-check on
`test_test_and_line_counts_in_docs` (expected `53,333`,
docs still said `53,331`). Regenerated with
`~/workspace/cap-sweep-scratch/s142/regen_census.py`:
total lines 2,264,013 → **2,264,058** (+45), test
functions 53,331 → **53,333** (+2), test files 2,561, total
files 5,868, `nomorals/` lines 1,472,362 → **1,472,367** (+5:
the span-floor block and the narrowed except), `nomorals/`
files 3,280 — all else unchanged. README.md updated in 3
spots and `docs/SUITE_RUNTIME.md` updated (branch
`feat/games-classes-improve-slice234`, same date
2026-12-21) in the same commit; no `.py` file was added
or removed between the final regen and the commit.
`tests/test_stale_numbers.py` **7/7** after regen (it was
7/7 at base too, and failed 6/7 before the regen).
`tests/test_no_direct_clock.py` **2/2** at base and after.

## Leftovers

- The remaining commerce-organ failures, unchanged by this slice
  (**6 failures, 0 errors**): camel ×2 (chart-deterministic
  env gap — matplotlib missing, no installs; ensure_job stale
  pin), matplotlib ×1 (env gap), pass91 ×3 (pandas ×2 env gap,
  health-loop verifier drift ×1). Cluster D is now closed.
  The largest remaining fixable items are the ensure_job stale
  pin and the health-loop drift, at ×1 each.
- The remaining social-organ failures, unchanged by this slice:
  **2 failures, 0 errors** — G ×2, `cryptography` missing in
  this cell: `test_small_fixes_pass4.py::test_crypto_rung_generates_cert_without_openssl`,
  `test_step9_bots.py::TestBaileysGuard::test_encrypted_backup_roundtrip`.
  (No installs — do not install `cryptography`.)
- Adjacent, outside both organs:
  `tests/test_play_delivery_contract.py` fails **6 of 19 alone**
  (re-run this slice; failset identical to slice 233's). 2 of
  the 6 are the same cluster-A stale plain-header pin, the
  other 4 are unrelated.
- No same-pattern chart helper was left unfixed: the `span`
  padding pattern exists only in `_render_chart_pil` in the
  module; the matplotlib rung does its own autoscaling.

## Files changed

- `nomorals/commerce/price_history.py` — the flat-series span
  floor in `_render_chart_pil` (lines 687-699) and the narrowed
  `chart_for` swallow (line 1106) (21 insertions / 1 deletion).
- `tests/test_gapfix_camel.py` — the flat-series and
  single-point pins (lines 371-424) (55 insertions).
- `README.md` — census re-pin, 3 spots (2,264,058 lines;
  53,333 test functions; branch slice234).
- `docs/SUITE_RUNTIME.md` — census re-pin (same numbers;
  branch slice234).
- `docs/CAPS_SWEEP_SLICE234.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s234/` —
  `failset.py` (junitxml extractor),
  `social_files.txt` (organ file list), `run_commerce.sh` /
  `run_social.sh` / `run_n9.sh` (repeat runners), `runs/`
  (base checks + commerce before/after + targets before/after
  ×3 + negctrl stages a/b/c + files before/after (camel +
  music) + stale before-regen / after-regen + ratchet + social
  plain + isolated + neighbours plain + isolated +
  play-delivery-contract `.txt/.xml`, `*_failset.txt` files),
  `ruff/` (base blobs + base/after outputs), `doctor.log`
  (exit 0, 14 ✓ / 8 ✗), `iso_home_social_after_iso/` +
  `iso_nmhome_social_after_iso/` (social isolated homes) +
  `iso_home_n9_neighbours_after_iso/` +
  `iso_nmhome_n9_neighbours_after_iso/`
  (neighbours isolated homes), `nm_home_doctor/` +
  `doctor_home/` (isolated doctor homes),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_final.txt` (real-home snapshots) +
  `realhome_leaked/` (the moved files),
  `negctrl_fixed_test_gapfix_camel.py` /
  `negctrl_fixed_price_history.py` (negative-control restore
  sources), `probe_chart.py` / `probe_chart.txt` /
  `probe_chart_after.txt` (flat/single-point mechanism +
  after-render proof), `regen_after.txt` (live census
  numbers), `tmp/` (pytest TMPDIR).
