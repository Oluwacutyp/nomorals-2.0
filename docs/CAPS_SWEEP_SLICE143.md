# Caps sweep — slice 143: share the layering scan, layering file ~80% faster

## What this slice did

`tests/test_layering.py` parsed the same 3,280-file tree ~13 times per
run — once in each of the three scan functions, once in
`test_every_module_parses`, once in `test_public_api_is_declared`,
once over the core subset, and once inside each of eight pin tests'
"who statically imports this module" loops — and each full-tree pass
cost ~20 s of parse plus ~10 s of walk. That repeated work was nearly
the whole file runtime (baselines 413 s / 351 s, both 34/34 green).
This slice computes each file's layering facts once per process and
shares them across every scan and every pin-test importer loop
(`_module_facts` + `_static_importers` in `tests/test_layering.py`).

No assertion was weakened, nothing was skipped, no pin or layer
changed, no production code touched. The scans return byte-identical
results before and after (proven by direct comparison, see below).
The file now runs in **83 s / 73 s** (was 413 s / 351 s) with
identical verdicts — **35/35** (34 + 1 new test pinning the sharing)
— and `test_16_layering_green` now passes in **74 s** (was 483 s in
slice 141), giving the 600 s subprocess timeout ~8× headroom instead
of ~50 s.

Worktree `~/workspace/nomorals-2.0-gc-s143`, base `ae7a7293`
(slice 142 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s143/tmp`.

## Method

1. Read `tests/test_layering.py` first and counted the full-tree
   passes: `scan_layering`, `scan_missing_imports`,
   `scan_dynamic_imports` (3), `test_every_module_parses`,
   `test_public_api_is_declared`, `test_core_has_no_intra_project_imports`
   (core subset), and the importer loops in 8 pin tests
   (`test_tools_codews`, `test_tools_commitments_standalone`,
   `test_tools_health_standalone`, `test_tools_integrations`,
   `test_tools_models_provision`, `test_tools_offline`,
   `test_tools_shows`, `test_tools_travel`).
2. Profiled before touching anything: two baseline runs
   (`--durations=20`) plus an isolation profile
   (`profile.py`, `profile_base.txt`) timing each scan function,
   the full-tree parse, `iter_modules`, and the heavy pin-test
   imports separately.
3. Implemented the lever the profile supports (shared derived
   facts — see decision table), then proved equivalence
   (`equiv_probe.py`: the three scans plus all eight importer
   answers, base extraction vs worktree, byte-identical) before
   running any after-timings.

## Profile evidence

### Baselines (base `ae7a7293`, worktree pre-edit)

| run | passed / failed | wall | pytest time |
|---|---|---|---|
| layering run 1 | 34 / 0 | 413 s | 412.0 s |
| layering run 2 | 34 / 0 | 351 s | ~349 s |

Slowest-20, run 1 (run 2 in brackets): the three scan tests
(`test_dynamic_imports_are_frozen` 31.4 s [32.3 s],
`test_no_upward_imports` 31.3 s [26.9 s],
`test_missing_imports_are_frozen` 31.0 s [26.6 s]) and the eight
importer-loop pin tests (`test_tools_models_provision` 45.4 s
[28.0 s], `test_tools_offline` 36.8 s [26.8 s],
`test_tools_shows` 35.8 s [28.1 s], `test_tools_travel` 34.7 s
[28.8 s], `test_tools_integrations` 30.6 s [26.6 s],
`test_tools_commitments_standalone` 27.8 s [28.1 s],
`test_tools_codews` 27.7 s [26.5 s], `test_tools_health_standalone`
27.0 s [26.9 s]) — 11 tests at ~26–45 s each. Then
`test_every_module_parses` 20.5 s [17.7 s] and
`test_public_api_is_declared` 18.7 s [17.2 s]. The other 21 tests
total ~14 s. The top 13 tests are ~399 s of run 1's 413 s.

### Isolation profile (`profile_base.txt`, base tree)

| measurement | result |
|---|---|
| `iter_modules()` tracked / untracked | 0.1 s / 0.5 s |
| `git ls-files` alone | 0.07 s |
| read + parse all 3,280 files, holding the trees | 59.1 s, **RSS 2,687 MB** |
| `scan_layering()` alone | 36.1 s |
| `scan_missing_imports()` alone | 42.2 s |
| `scan_dynamic_imports()` alone | 33.7 s |
| first import `nomorals.tools.models_provision` | 1.9 s |
| first import `nomorals.agents.partner.runtime_meta` | 1.6 s |
| first import `nomorals.tools.offline` / `travel` / `shows` | ~0.0 s each |

Two conclusions, both measured, not assumed:

- **The repeated parse is the cost, not the imports.** The heavy
  pin-test modules import in ~0–2 s; their ~26–45 s test times are
  almost entirely the importer loop's full-tree re-parse + walk.
  Slice 140's "real first-import cost per heavy module family" was
  the wrong diagnosis for the pin tests — the import is the small
  part; the loop's re-scan is the large part.
- **Caching raw AST trees is not viable.** Holding all 3,280 trees
  costs ~2.7 GB RSS on a 73 MB source tree — on this 8 GB box, with
  the suite's OOM history, that trades a slow file for a
  memory-blown one. Only the *derived* facts may be cached.

## Decision, with evidence

| Option | Evidence | Verdict |
|---|---|---|
| Share derived per-file facts across all scans and importer loops (`_module_facts`: static-import targets, dynamic-import targets, `__all__` names; `_static_importers` over the same cache) | 13 full-tree passes → 1; each pass ~26–36 s; derived facts are a few tens of MB vs 2.7 GB for trees; equivalence probe byte-identical (below). | **Accepted.** |
| Cache raw `ast` trees | 2,687 MB RSS measured — OOM risk on this box. | Rejected. |
| Cache `iter_modules()` / the `git ls-files` list | 0.1–0.5 s per call — not a bottleneck; caching the git index would add staleness risk for ~5 s/run. | Rejected. |
| Persist the scan to disk across runs | Would add a staleness contract the health gate (`nomorals/os/update.py` calls `scan_layering()` in its own process) must not depend on; the in-process win already clears the bar by ~5×. | Rejected. |
| Raise the `test_16` timeout default | The knob already covers that; it is not a speedup. | Not done. |

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | `_ModuleFacts` (per-file derived facts) + `_FACTS_CACHE` keyed on `(path, mtime_ns, size)` + `_module_facts()` (parse once, mine, drop the tree) + `_dynamic_import_targets()` / `_declared_all()` (the exact extraction rules the scans/tests used inline, factored out) + `_static_importers()` (one shared importer lookup). The three scan functions, `test_every_module_parses`, `test_core_has_no_intra_project_imports`, `test_public_api_is_declared`, and the 8 pin-test importer loops read the shared facts instead of re-parsing. No assertion, pin, layer, or frozen set touched. |
| `README.md`, `docs/SUITE_RUNTIME.md` | Census re-derived (the 1 new test moves it by 1): 53,219 → **53,220** test functions, 2,258,798 → **2,258,812** lines. |
| `docs/CAPS_SWEEP_SLICE143.md` | This doc. |

No production code touched, no pin changed, no assertion weakened,
nothing skipped.

### The new test

`test_scan_facts_are_shared_across_scans` (1 test) pins the
mechanism: `_module_facts` returns the *identical* object for the
same file before and after all three scans run (identity, not just
equality), and that cached record equals a fresh parse of the same
file (imports, dynamic targets, `__all__`). If a future refactor
drops the sharing, this test fails instead of the file silently
going back to ~400 s. It is not a timing assertion — no runtime
number is asserted anywhere.

**Fail-on-base.** Proven in the pristine base extraction
(`~/workspace/cap-sweep-scratch/s143/base-wt`, `git archive` at
`ae7a7293`, test method copied in): the test FAILS there
(`newtest_base.txt` / `.xml`, exit 1 — `NameError: name
'_module_facts' is not defined`), and PASSES after in both
after-runs (2.6 s each, `layering_after1.xml` /
`layering_after2.xml`).

### Equivalence proof (stronger than the verdicts alone)

`equiv_probe.py` runs the three scans plus all eight importer
answers in the base extraction and in the worktree and diffs the
output: **byte-identical** (`equiv_base.txt` vs `equiv_after.txt`
— the only diff line is the appended `exit=` marker).
`scan_layering`: 0 new lines, same known lines / seen pairs,
3,280 modules scanned, in both. `scan_missing_imports` and
`scan_dynamic_imports`: identical pair sets in both. All eight
importer lists identical in both.

## Before / after

### `tests/test_layering.py` (34 tests → 35 with the new test)

| | before (base `ae7a7293`) | after |
|---|---|---|
| passed / failed | 34 / 0 (run 1), 34 / 0 (run 2) | **35 / 0 (run 1), 35 / 0 (run 2)** |
| elapsed (wall) | 413 s, 351 s (mean 382 s) | **83 s, 73 s (mean 78 s) — 79.6% faster, 4.9×** |
| pytest time | 412.0 s, 350.4 s | **81.1 s, 72.5 s** |

After-run slowest list (run 1): `test_dynamic_imports_are_frozen`
53.7 s [48.9 s run 2] — it is the first test in alphabetical order
that needs the whole tree, so it pays the single remaining
full-tree parse (~20 s quiet, ~50 s contended in these runs; the
isolation profile's 59.1 s parse was likewise contention-inflated).
Everything else is ≤2.6 s: `test_no_upward_imports` 1.1 s (was
31.3 s), `test_missing_imports_are_frozen` 1.1 s (was 31.0 s),
`test_every_module_parses` 0.6 s (was 20.5 s),
`test_public_api_is_declared` ~1 s (was 18.7 s), the eight
importer-loop pin tests 0.9–2.0 s (were 26–45 s). The one
remaining full-tree parse is the floor for a static-analysis gate
that must reflect the current tree; nothing else in the file now
costs more than ~3 s.

### `test_16_layering_green` alone

| | before (slice 141) | after |
|---|---|---|
| result | PASS (483 s) | **PASS** — `1 passed` (`test16_alone_after.txt` / `.xml`) |
| elapsed | 483 s pytest | **74 s** (73.6 s pytest) |

The 600 s subprocess timeout now has ~526 s of headroom instead
of ~50–117 s. No knob override was needed or used.

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base extraction) | after (worktree) |
|---|---|---|
| collected | 248 | 249 (+1 new test) |
| passed / failed / skipped | 248 / 0 / 1 | **249 / 0 / 1 — identical verdicts** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 1159 s wall (1157.0 s pytest) | **263 s wall (260.4 s pytest) — 77% faster** |

**Contaminated-attempt note.** The first neighbours before-run was
run in `base-wt` AFTER the new test method had been copied into
that extraction for the fail-on-base proof, so it collected 249
with 2 failures (the inserted test, plus `test_16` failing only
because its subprocess ran the file containing the inserted test).
It contributed no numbers: `base-wt` was re-extracted pristine
(verified 0 "test_scan_facts_are_shared" mentions) and the whole
before-run re-run from scratch — the 248/0/1, 1159 s numbers above
are from that clean re-run (`neighbours_before_clean.txt` /
`.xml`). The contaminated run's files were overwritten by the
clean re-run; its outcome is recorded here only.

### Own tests (scan-helper consumers)

`test_slice141_dynamic_imports.py`,
`test_update_health_layering.py`, `test_gapfix_updategate.py`
(15 tests: they call `scan_dynamic_imports` / `scan_layering` via
the health gate).

| | before (worktree pre-edit) | after (worktree) |
|---|---|---|
| passed / failed | 12 / **3** | 12 / **3 — identical failure names** |
| failures (both runs, identical) | `test_baseline_pairs_are_the_accepted_set`, `test_health_layering_green_on_real_tree`, `test_known_violations_untouched_by_this_lane` — all pre-existing staleness in old pins: `KNOWN_VIOLATIONS` has grown from the 16 pairs those tests pin (1686b544 era) to 34 grandfathered lines ("layering ok: 34 known grandfathered, 0 new" vs the pinned "18 known grandfathered"), unrelated to this slice — no pin or frozen set was touched, and the live verdict the health gate reports is still 0 new violations | identical 3 names, identical failure lines (diff of the FAILED/AssertionError lines is empty) |
| elapsed | 238 s | **57 s** |

### Census (the +1 test)

`regen_census.py` (slice 142's one-step regeneration, the test's
own `_tree_counts`): test functions 53,219 → **53,220**,
total lines 2,258,798 → **2,258,812** (+14 net lines in the test
file); test files 2,555, total files 5,862, `nomorals/` files
3,280 / lines 1,471,444 — all unchanged. Pasted into README.md
(3 spots) and `docs/SUITE_RUNTIME.md` (3 spots + date/branch
line); no stale figure remains in either doc (grep for the old
numbers returns nothing). No `.py` file was added/removed between
running the regeneration and committing.

`tests/test_stale_numbers.py` (7 tests): **7 / 0 after**
(`stale_after.txt` / `.xml`, 5 s, exit 0). Adjacent doc-count
file `tests/test_audit_fix_docs.py` (15 tests): **15 / 0 after**
(`audit_docs_after.txt` / `.xml`, exit 0).

### Ruff on touched files

- Before: **3 errors** — SIM108 ×2, SIM102 ×1
  (`ruff_before.txt`).
- After: **3 errors — identical codes**
  (`ruff_after.txt`, diff of code counts empty). No new ruff error
  was introduced; the pre-existing ones were left alone. (The
  SIM102 moved with the `__all__` extraction into `_declared_all`;
  the code is unchanged.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s143/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s143/tmp`.

- Exit code: **0**, 351 s (~5.9 min), captured directly from the
  foreground run.
- **Restart note (slice-124/128 handling).** Attempt 1 was killed
  mid-run by a runtime/VM restart: no pytest process survived, the
  log stopped mid-health-check (last line 13:49:57, no exit line,
  no summary). The worktree was verified intact afterwards
  (`git status` showed only the intended edit, still at base
  `ae7a7293`), the whole doctor run was re-run from scratch with a
  fresh `NM_HOME` (attempt 2: exit 0, 351 s), and both attempts are
  reported here — the killed attempt contributed no numbers.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–142.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s143/doctor.log`.

## Leftovers

- The layering file's remaining cost is one full-tree parse
  (~20 s quiet, ~50 s contended) paid by whichever scan runs
  first, plus ~25 s of pin-test imports and per-test work. That
  parse is the floor for a gate that must reflect the current
  tree; removing it would need a cross-run disk cache with a
  staleness contract the health gate must not depend on — not
  worth it at ~78 s total.
- The 3 own-test failures above are pre-existing staleness in old
  `KNOWN_VIOLATIONS` pins (16 pairs pinned vs 34 live
  grandfathered lines; the health gate itself reports 0 new
  violations). Re-pinning those old tests to the live set is a
  separate slice, not this one — this slice touched no pin.
- `test_stale_numbers.py` will go stale again by construction on
  the next slice that adds a test; the one-step regeneration is
  `~/workspace/cap-sweep-scratch/s142/regen_census.py` (see slice
  142's doc).

## Files changed

- `tests/test_layering.py` — shared per-file facts cache + shared
  importer lookup + 1 new test (188 insertions, 143 deletions).
- `README.md` — census re-derived (3 spots).
- `docs/SUITE_RUNTIME.md` — census re-derived (3 spots + date/branch).
- `docs/CAPS_SWEEP_SLICE143.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s143/` —
  `baseline.sh` / `layering_before1.txt` / `.xml` (34: 34/0, 413 s)
  / `layering_before2.txt` / `.xml` (34: 34/0, 351 s),
  `profile.py` / `profile_base.txt` (isolation profile: scans
  33–42 s, trees 2.7 GB RSS, imports ~0–2 s),
  `equiv_probe.py` / `equiv_base.txt` / `equiv_after.txt`
  (byte-identical scan outputs), `base-wt/` (pristine-base
  extraction at `ae7a7293` via `git archive`; re-extracted once
  after the fail-on-base insertion contaminated it — see
  neighbours note), `newtest_base.txt` / `.xml` (new test FAILS
  on base, NameError), `neighbours_before.sh` /
  `neighbours_before_clean.txt` / `.xml` (248: 248/0/1, 1159 s;
  the contaminated first attempt's files were overwritten by the
  clean re-run), `verify.sh` / `layering_after1.txt` / `.xml` (35:
  35/0, 83 s) / `layering_after2.txt` / `.xml` (35: 35/0, 73 s) /
  `test16_alone_after.txt` / `.xml` (1 passed, 74 s) /
  `neighbours_after.txt` / `.xml` (249: 249/0/1, 263 s) /
  `own_after.txt` / `.xml` (15: 12/3, 57 s),
  `own_before.txt` / `.xml` (15: 12/3, 238 s),
  `ruff_before.txt` / `ruff_after.txt` (3 errors, identical codes),
  `regen_after.txt` (census 53,220 / 2,258,812),
  `stale_after.txt` / `.xml` (7: 7/0),
  `audit_docs_after.txt` / `.xml` (15: 15/0),
  `doctor.log` (exit 0, attempt 2, 351 s; attempt 1 killed by a
  runtime restart mid-run, no numbers), `nm_home/` (fresh doctor
  home), `tmp/` (`TMPDIR`).
