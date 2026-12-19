# Caps sweep — slice 142: re-derive the stale README/SUITE_RUNTIME census

## What this slice did

`test_stale_numbers.py::test_test_and_line_counts_in_docs` (slice 112's
item) was failing at base: the docs still quoted the slice-54 census
(2026-12-16), while the live tree had grown past it — 53,219 test
functions live vs 53,013 pinned, a gap of 206 that had widened by ~1 per
new test added since slice 112 (53,182 live at slice-112 base, gap 169;
+37 test functions across slices 112–141).

This slice re-derives the census with the test's OWN counting method and
updates the two docs the test checks (`README.md`,
`docs/SUITE_RUNTIME.md`) to the live numbers. Docs-only change: no
production code touched, no test assertion touched, no test weakened,
nothing skipped. After the fix the target test passes and the whole
`test_stale_numbers.py` file is green (7/7).

Worktree `~/workspace/nomorals-2.0-gc-s142`, base `198be5a6`
(slice 141 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s142/tmp`.

## Method

1. Read `tests/test_stale_numbers.py` first. The target test
   (`TestDocNumbersDerived.test_test_and_line_counts_in_docs`) does NOT
   pin numbers in the test itself — it derives the live counts with
   `_tree_counts()` and asserts the docs say exactly those numbers:
   - test functions: `grep -rhE '^\s*(async )?def test_'` over every
     `*.py` under `tests/` (regex `^\s*(?:async )?def test_`, multiline).
   - test files: `tests/test_*.py` count.
   - lines/files: every `*.py` in the repo except `.git`,
     `__pycache__`, `build`, `dist`, `.venv`, `data`, `backups`,
     `models`, `artifacts`; lines are non-blank, non-comment
     (`line.strip()` and not starting with `#`); `nomorals/` is the
     same count restricted to the top-level `nomorals/` package.
   - It checks `README.md` and `docs/SUITE_RUNTIME.md` for
     `"{test_defs:,} test functions"`, `"{total_lines:,} non-blank"`,
     `"{total_files:,} files"`,
     `"{nom_lines:,} lines in \`nomorals/\` across {nom_files:,} files"`,
     plus `"{test_files:,} test files"` in README and
     `"Test files:** {test_files:,}"` in SUITE_RUNTIME.
2. Re-measured at base with the test's own function (not a different
   method — a count derived another way would just drift again):
   `count_live.py` imports `tests.test_stale_numbers._tree_counts`
   and prints the six numbers (`count_live.txt`).
3. Grepped for every other occurrence of the stale numbers: no `.py`
   file pins them (the only census pins in tests are the
   `registry_census.py` ones, untouched); the stale figures appear
   only in `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
   (4 spots, incl. the Date/branch line). Updated all of them to the
   live numbers with the measured date (2026-12-18) and this branch
   (`feat/games-classes-improve-slice142`).
4. Re-ran the regeneration after the edits (`regen_census.py`,
   `regen_after.txt`): the live numbers are unchanged by the edits —
   expected, since only `.md` files changed and `_tree_counts`
   counts `.py` files only — and match what was pasted. No stale
   figure remains in either doc (grep for the six old numbers
   returns nothing).

## The numbers (before / after)

| Count | pinned (slice 54, 2026-12-16) | live at base 198be5a6 | gap closed |
|---|---|---|---|
| test functions | 53,013 | **53,219** | +206 |
| test files | 2,549 | **2,555** | +6 |
| total files (`.py`, repo-wide) | 5,851 | **5,862** | +11 |
| total lines (non-blank, non-comment) | 2,251,745 | **2,258,798** | +7,053 |
| files in `nomorals/` | 3,276 | **3,280** | +4 |
| lines in `nomorals/` | 1,470,350 | **1,471,444** | +1,094 |

Slice-112 base for reference: 53,182 test functions live vs 53,013
pinned (gap 169). The gap grew 169 → 206 across slices 112–141
(+37 test functions), exactly the ~1-per-new-test drift the task
describes; slice 141's 2 new tests account for the last +2.

## Decision: keep the pinning design, document the regeneration (option (a))

The test's design DOES make the numbers go stale on every new test
by construction — that is the point of the gate ("a lane that moves a
count updates … the doc lines this test names, in the same ship").
The alternative — deriving the expected numbers live inside the
test — would be a tautology and was rejected with evidence: the
test already derives the live counts with `_tree_counts()` and
asserts them against the doc text; if the doc text were produced
by the same derivation, both sides would be identical by
construction and the test could never fail, defeating its stated
intent ("a stale number fails the suite"). So the design stays,
and the regeneration is a one-step command instead:

```bash
TMPDIR=~/workspace/cap-sweep-scratch/s142/tmp \
  ~/.venv-s10/bin/python ~/workspace/cap-sweep-scratch/s142/regen_census.py <worktree>
```

`regen_census.py` (scratch, not committed — the test does not need
it to stay green) calls the test's own `_tree_counts()` and prints
the six numbers plus the exact doc lines to paste into README.md
(banner line, Honest-status paragraph, Development comment) and
`docs/SUITE_RUNTIME.md` (Current measured shape), updating the
measured date/branch to the current slice. Rule for the next
census slice: run it, paste, re-run the file — and add/remove no
`.py` file between running it and committing, or the counts drift
again by construction.

No new test was added: the existing test IS the pin for this
outcome, and adding a test file would itself move the counts this
slice just fixed.

## What changed

| File | Change |
|---|---|
| `README.md` | Banner: 53,013 → **53,219** test functions, 2,549 → **2,555** test files (measured 2026-12-18 on `feat/games-classes-improve-slice142`). Honest status: 2,251,745 → **2,258,798** lines, 5,851 → **5,862** files, 1,470,350 → **1,471,444** lines in `nomorals/` across 3,276 → **3,280** files, 53,013 → **53,219** test functions in 2,549 → **2,555** test files. Development comment: same test-function update. |
| `docs/SUITE_RUNTIME.md` | Date/branch: 2026-12-16 `feat/games-classes-improve-slice54` → 2026-12-18 `feat/games-classes-improve-slice142`. Test files 2,549 → **2,555**; test functions 53,013 → **53,219**; Python in repo 2,251,745 → **2,258,798** lines across 5,851 → **5,862** files (1,470,350 → **1,471,444** lines in `nomorals/` across 3,276 → **3,280** files). |
| `docs/CAPS_SWEEP_SLICE142.md` | This doc. |

No `.py` file changed; no test assertion changed.

## Before / after

### `test_test_and_line_counts_in_docs` alone

| | before (base `198be5a6`, worktree pre-edit) | after |
|---|---|---|
| result | **FAIL** — `'53,219 test functions' not found in README.md` (first assertion; `stale_target_before.txt`) | **PASS** — `1 passed`, 7.0 s pytest (`stale_target_after.txt` / `.xml`, exit 0) |

### `tests/test_stale_numbers.py` (7 tests, full file)

| | before | after |
|---|---|---|
| passed / failed | 6 / 1 | **7 / 0** |
| failure | `test_test_and_line_counts_in_docs` only | none |
| elapsed | 5.7 s pytest | **6.5 s pytest** |

### Adjacent doc-count file

`tests/test_audit_fix_docs.py` (15 tests; reads README/SUITE_RUNTIME
for the other census lines — tool/schema counts — which this slice
does not touch): **15 passed after** (`audit_docs_after.txt` /
`.xml`, 28.5 s, exit 0).

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after (worktree) |
|---|---|---|
| collected | 248 | 248 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1 — identical** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 1045.8 s wall | **1060.0 s wall (1057.5 s pytest)** |

**Restart note (slice-124 handling).** The first before-run attempt
was killed mid-run by a runtime/VM restart at ~440 s (32 dots of
progress, no XML, no EXIT line; `neighbours_before.txt` from that
attempt is the 32-byte partial). The worktree was verified intact
after the restart (only the two intended `.md` edits, still at base
`198be5a6`) and the whole before-run was re-run from a pristine
base extraction (`~/workspace/cap-sweep-scratch/s142/base-wt`,
`git archive` at `198be5a6` — verified README still quotes
53,013 there). All before-numbers above come from that extraction
(`neighbours_before.sh` / `.txt` / `.xml`); the killed attempt
contributed no numbers. The before-run being green at base is
expected: slice 141 had already fixed the layering, so the
neighbour set was 248/0/1 before this slice started, and a
docs-only change cannot move it.

### Ruff on touched files

Not applicable: the touched files are Markdown only.
`ruff check README.md docs/SUITE_RUNTIME.md` → "No Python files
found under the given path(s)", all checks passed, exit 0
(`ruff_after.txt`). No `.py` file was touched, so no new ruff
error exists to introduce.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s142/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s142/tmp`.

- Exit code: **0**, single attempt, ~290 s (~4.8 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines: no
  LLM provider configured, so Devon runs on the scripted mock
  provider; native libs (`libvecsim`, `libmlptrain`, `libbpe`,
  `libmemextract`) not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–141.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s142/doctor.log`.

## Leftovers

- The census goes stale on every new test by construction (this
  slice's own doc is `.md`, so it does not move the counts — but
  the next slice that adds a test file or test function will).
  The fix for the next slice is the one-step regeneration command
  above (`regen_census.py` in scratch); it takes ~10 s and the
  file re-run takes ~7 s. A standing alternative — a CI-side
  regeneration job that re-derives and amends the docs — is a
  process decision for the owner, not this slice.
- `docs/CAPS_SWEEP_SLICE54.md` remains the historical record of
  the last full re-measurement method; the numbers there
  (53,013 / 2,549 / 2,251,745) are now superseded by this slice's
  table and must not be quoted as current.

## Files changed

- `README.md` — census numbers re-derived (3 spots).
- `docs/SUITE_RUNTIME.md` — census numbers re-derived (4 spots).
- `docs/CAPS_SWEEP_SLICE142.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s142/` —
  `count_live.py` / `count_live.txt` (live counts via the test's
  own `_tree_counts`), `regen_census.py` / `regen_after.txt`
  (one-step regeneration script + its post-edit output),
  `stale_target_before.txt` (target FAIL at base),
  `stale_file_before.txt` / `.xml` (7: 6/1 at base),
  `stale_target_after.txt` / `.xml` (target PASS),
  `stale_file_after.txt` / `.xml` (7: 7/0),
  `audit_docs_after.txt` / `.xml` (15 passed),
  `neighbours_before.sh` / `.txt` / `.xml` (248: 248/0/1, pristine
  base extraction; the killed first attempt's 32-byte partial
  `neighbours_before.txt` was overwritten by the re-run),
  `neighbours_after.sh` / `.txt` / `.xml` (248: 248/0/1),
  `ruff_after.txt` (ruff N/A on `.md`),
  `doctor.log` (exit 0, single attempt, ~290 s), `nm_home/`
  (fresh doctor home), `base-wt/` (pristine-base extraction at
  `198be5a6` via `git archive`), `tmp/` (`TMPDIR`).
