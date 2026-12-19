# Caps sweep — slice 169: self-enforcing guard test for lazy constants

## What this slice did

Slice 168's leftover, verbatim: "Future patch sites are the remaining
risk: the `mock.patch`-only rule is now stated in the slice-160–167
docstrings plus the `_tmp_dbs` docstring, but nothing enforces it — a
guard test that fails if a lazy constant becomes a real `__dict__`
attribute would make the audit self-enforcing (follow-up, not this
slice)."

This slice builds that guard: `tests/test_lazy_constants_guard.py`
(4 tests, ~51 s). It fails on a deliberately frozen constant (proven
twice: a real `__dict__` attribute in production code, and a
`monkeypatch.setattr` site in a test file) and passes on the clean
tree, alone and in combination with the files whose patch sites it
guards, in both orders. No production code was touched, no assertion
weakened, no test skipped. The one count change anywhere is the census
moving by the 4 new guard tests.

Worktree `~/workspace/nomorals-2.0-gc-s169`, base `0319d900`
(slice 168 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s169/tmp`. All probes used a
sacrificial `HOME` plus isolated `NM_HOME`s. The organ pytest runs
ran with the real environment, as in slices 160–168 — see "Real-home
note".

## Method

1. Read `docs/CAPS_SWEEP_SLICE168.md` and re-ran its inventory scan
   from scratch (all 32 `__getattr__` sites) instead of trusting the
   doc — confirmed 19 lazy-constant names / 15 modules, with one
   correction to the lazy-import record (see "Inventory verification").
2. Read the existing standing guards and followed the closest shapes:
   `tests/test_nie_guard.py` (slice 10, AST live scan + pinned
   allow-list, unittest), `tests/test_slice141_dynamic_imports.py`
   (slice 141, live scan + pinned sets, unittest, ~25 s), and the
   `test_no_direct_clock.py` ratchet (AST scan + pinned baseline).
   The guard follows them: unittest, `setUpClass` runs the AST passes
   once, live scan + pinned inventory (the slices 141/144 shape:
   re-measure live, re-pin).
3. Proved the exact failure the guard must catch with a probe
   (freeze vs `mock.patch.object`), in a fresh process with
   sacrificial homes.
4. Wrote the guard, proved it fails on a deliberately frozen tree
   (two variants) and passes clean, then ran it alone, in combination
   with the guarded files in both orders, against the standard
   neighbours, ruff, the census regen, and doctor.

## Inventory verification (re-derived, not copied)

Re-ran the slice-168 enumeration: `grep -rn "def __getattr__"`
over `nomorals/` returns **32 sites**, identical to slice 168's
list (`getattr_sites.txt`). A prototype AST extractor that pulls the
served names out of each module-level `__getattr__` body
(`proto_extract.py`) reproduces the 19-name / 15-module lazy-constant
inventory exactly (`CONSTANTS MATCH SLICE-168 INVENTORY: True`).

One drift from slice 168's record, found by the live scan:
`nomorals/media/imggen/__init__.py` serves **three** lazy-import
names, not the two slice 168's summary named — `MaskProvisionFlow`
is a third `if name ==` branch (`imggen/__init__.py:82`). The guard
pins the live truth (3 names). No lazy constant changed.

The class-fallback record needed a correction during guard
development, too: the first scan version only looked at top-level
classes and missed `nomorals/agents/context.py::_LazyAgentScheduler`,
which is a class defined *inside* a factory function
(`build_context`). The scan now walks nested classes; all 6
fallbacks pin correctly (their real class names:
`_LazyAgentScheduler`, `SharedTab`,
`ExtendedRepresentationLedger`, `_RenderedCaptureTab`,
`AsyncDatabase`, `_ContextBoundRegistry`).

## Probe evidence

`~/workspace/cap-sweep-scratch/s169/probe_freeze_spec.py`
(`probe_freeze_spec.txt`), `probe_after.py` (`probe_after.txt`),
`probe_all_modules.py` (`probe_all_modules.txt`). Sacrificial
`HOME`, `NM_HOME=A` then `NM_HOME=B`. Guard: every probe aborts
unless `nomorals.__file__` is the worktree copy.

### Freeze probe — the specification of the guard

| Case | Mechanism | Result |
|---|---|---|
| baseline | fresh import of `legal/portfolio`, `legal/regulatory`, `travel/whitelabel` | `BASELINE-LAZY: True` — names absent from `__dict__`, values under `NM_HOME=A` |
| home-follow | `NM_HOME` switched A → B in-process | `FOLLOWS-NM_HOME-IN-PROCESS: True` — values move to the B paths (`nm_home` re-reads `os.environ` on every call; `limits.cap`/`env_int` likewise) |
| (b) freeze | `MonkeyPatch().setattr(portfolio, "_DEFAULT_DB", ...)` + `undo()` | `FROZEN-BY-MONKEYPATCH: True` — after undo the name is in `__dict__` and the value stays on the captured home even under `NM_HOME=C`. (Note: the captured value is the lazy value at *patch* time — in this probe the B path, because the home had already switched to B before patching; slice 168's probe captured the A path for the same reason. The freeze proof is `in __dict__` AND no longer following the home, not the particular captured path.) |
| (c) clean `mock.patch` | fresh process, `mock.patch.object` only on the three names | `INSIDE-PATCH-WINS: True`, `LAZY-RESTORED-AFTER-MOCK-PATCH: True` — wins inside, absent from `__dict__` and following `NM_HOME=B` after exit |
| outline | `NM_BOOKS_ORGANIC_CHAPTERS` 111 → 222 in-process | `OUTLINE-FOLLOWS-ENV: True`, names never in `__dict__` |

In the frozen process, a later `mock.patch.object` only masks the
frozen value — it cannot un-freeze a freeze already made (slice 168's
probe Case 2, same shape). All three probes:
`FILES-CREATED-UNDER-SACRIFICIAL-HOME: []` — importing the modules
and reading the constants creates no files.

### All-modules subprocess shape (`probe_all_modules.py`)

One fresh interpreter importing all 15 lazy-constant modules:
**3.28 s total import**, zero failures across all four phases
(A-read, outline env switch, B-read, `mock.patch.object` leg for
every name), zero files created. This is the shape the guard's
subprocess leg uses — a single subprocess is fast enough that
per-module subprocesses are unnecessary.

## Design decisions

* **Placement:** a new file, `tests/test_lazy_constants_guard.py`,
  rather than extending an existing guard file — the subject (lazy
  constants), the mechanism (runtime laziness + static patch-site
  scan), and the inventory are all new, and the file carries its own
  `--worker` subprocess mode. It follows the `test_nie_guard.py` /
  `test_slice141_dynamic_imports.py` shape (unittest, `setUpClass`
  shared scans, pinned inventory, failure messages that name the
  item and the fix).
* **Enumeration: live scan + pinned inventory** (slices 141/144
  precedent). `test_inventory_matches_live_scan` extracts the names
  served by every module-level `__getattr__` in `nomorals/` and
  asserts they equal the pinned `LAZY_CONSTANTS` (19 names),
  `LAZY_IMPORTS` (~300 names, 11 modules), and `CLASS_FALLBACKS`
  (6). A new lazy constant, lazy import, or `__getattr__` site
  anywhere fails the test until it is classified and the pin is
  updated — the inventory cannot go stale silently. The dynamic legs
  iterate over the pinned list, so a newly pinned constant is
  covered as soon as it is pinned. The extractor handles `name ==
  "X"`, `name in (...)`, `name in NAME` / `NAME.get(name)` /
  `NAME[name]` over module-level and function-local literal
  collections, plus the `media/__init__` special case (names from
  `standalone.SUBPACKAGES` plus the top-level `*.py` stems in
  `nomorals/media/` — `_MEDIA_MODULES` is a directory listing, not
  a literal, so the stem set is pinned from the live listing).
* **Scope — lazy imports: in the static scan and the inventory,
  out of the dynamic legs.** Slice 168's note is answered with
  evidence: no lazy-import name has a patch site today (the static
  scan finds 0 freezing sites across all served names, constants +
  imports), but the same freeze mechanism would apply, so the
  static leg covers them. The dynamic `__dict__` legs cover lazy
  constants only, because at least one lazy import caches into
  `globals()` by design (`console/__init__.py:118` writes the
  imported class into the module dict on first access) — a
  `__dict__`-absence assertion would false-fail on it.
  Class-level instance fallbacks (6) are out of both legs: they are
  not PEP 562 at all — patching an instance attribute cannot freeze
  a module constant — but their sites are pinned so a new one is
  noticed.
* **Execution shape: both in-process and fresh-interpreter.**
  The in-process leg (`test_lazy_constants_not_frozen_in_process`)
  catches a freeze made by an earlier test in the same process —
  the slice-166 combined-run failure mode. A fresh-subprocess-only
  check would never see it and would be useless against the trap.
  The subprocess leg (`test_lazy_constants_follow_home_in_fresh_interpreter`)
  proves the constants are lazy by construction and really follow
  the current home (NM_HOME A → B, outline env vars 111 → 222,
  plus the `mock.patch.object` leg for every name). It runs under
  a sacrificial HOME/NM_HOME and asserts the worktree copy, so it
  never writes to the real home. The in-process leg never changes
  `os.environ` (that would pollute other tests) — it only checks
  `__dict__` absence; reading a constant does not freeze it.
* **Static leg coverage.** Flags only the freezing mechanisms:
  `monkeypatch.setattr` (`mp.` alias, `MonkeyPatch().setattr`,
  string-target form), bare `setattr(...)`, plain assignment to a
  lazy name, `__dict__` subscript assignment. `mock.patch` /
  `mock.patch.object` / `mocker.patch` are explicitly never flagged.
  A `monkeypatch.setattr` on a lazy module with a variable
  (unresolvable) attribute name is flagged — it cannot be proven
  safe statically. `del` is not flagged: deleting a
  `__getattr__`-served name that is not in `__dict__` raises, it
  cannot freeze. The scan parses only candidate files (text
  pre-filter: mentions `setattr`, `__dict__`, a lazy-constant name,
  or a lazy-module import path) — the unfiltered prototype took
  130 s; the guard's full run is ~51 s. One documented uncovered
  shape: a plain assignment to a lazy-import name in a file that
  imports the module only via `from nomorals import <name>` with no
  other marker (recorded in the guard docstring as a known limit).
* **No new freezing site was exposed.** The guard passes in
  combination with the guarded files in both orders, and the static
  scan finds 0 freezing sites — slice 168's audit stands, and no
  site had to be converted in this slice.

### Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside the
worktree with a `nomorals.__file__` guard. The guard itself asserts
in `setUpClass` and in the subprocess worker that `nomorals`
resolves to the repo root derived from the test file's own
`__file__` — a guard that checked the wrong checkout would pass
vacuously, so it aborts loudly instead. No run in this slice
resolved to the other checkout. (One probe hiccup, not the trap:
the first `probe_freeze_spec.py` run used the system `python3`,
which has no `_pytest`, and died on import — discarded, re-run
with the venv python.)

## Deliberate-freeze proof (the guard can fail)

`git archive` base extraction at `0319d900`
(`~/workspace/cap-sweep-scratch/s169/freeze-wt`), guard file copied
in, run with `PYTHONPATH=<extraction>`.

| Variant | Change in the extraction | Guard result |
|---|---|---|
| A — production freeze | `_DEFAULT_DB = "/tmp/frozen.db"` added as a real attribute in `nomorals/legal/portfolio.py` (the shape a save/restore leaves behind) | **2 failed, 2 passed** — both dynamic legs fail naming `nomorals/legal/portfolio.py _DEFAULT_DB` (in-process: "real `__dict__` attribute (value '/tmp/frozen.db')"; fresh-interpreter: same); inventory + static legs correctly pass (the `__getattr__` still exists; no patch site) |
| B — test patch site | `tests/test_freeze_site_probe.py` with `monkeypatch.setattr(portfolio, "_DEFAULT_DB", ...)` | **1 failed, 3 passed** — the static leg fails naming `tests/test_freeze_site_probe.py:7: monkeypatch.setattr FREEZES nomorals.legal.portfolio._DEFAULT_DB -- use mock.patch.object` |
| Clean | freeze reverted / probe file removed | **4 passed** |

Variant A was re-run after the ruff fixes to the guard file
(`freeze_A2`, same 2-failed result) and the clean re-run likewise
(`freeze_clean2`, 4 passed) — the proof holds for the final guard
file, not just the pre-ruff version.

## What changed

| File | Change |
|---|---|
| `tests/test_lazy_constants_guard.py` (new, 4 tests) | The guard. `LAZY_CONSTANTS` (19 names / 15 modules), `EXPECTED_PATH` + `OUTLINE_ENV` (the laziness proof table), `LAZY_IMPORTS` (~300 names / 11 modules, incl. the corrected 3-name `imggen` entry and the pinned media SUBPACKAGES + top-module sets), `CLASS_FALLBACKS` (6). Four tests: inventory-vs-live-scan, no-freezing-patch-site (static scan of `tests/` + `nomorals/`), not-frozen-in-process, follows-home-in-fresh-interpreter (subprocess `--worker` mode in the same file). Docstring records every design decision above. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,243 → **53,247** (+4, the new guard tests), test files 2,555 → **2,556**, total files 5,862 → **5,863**, total lines 2,260,348 → **2,261,105** (+757, the guard file's non-blank non-comment lines), `nomorals/` lines 1,471,796 → **1,471,796** (unchanged); date/branch → 2026-12-18 `feat/games-classes-improve-slice169`. |
| `docs/CAPS_SWEEP_SLICE169.md` | This doc. |

No production code was touched. No `.py` file was added or removed
between regen and commit. No assertion weakened, no test skipped.

## Before / after

### Guard test alone (new file — no base run exists)

| | after (final file) |
|---|---|
| collected | 4 |
| passed / failed | **4 / 0** in ~50 s (`guard_alone_final.txt`) |

(The pre-ruff version also passed 4/4, `guard_alone2.txt`; the
first version failed 1/4 on the nested-class fallback, which is how
the `_LazyAgentScheduler` miss was found and fixed — see
"Inventory verification".)

### Touched file — `tests/test_ten_packages_tier0.py` (not touched; re-run as the guarded-file baseline)

| | after |
|---|---|
| collected | 28 |
| passed / failed / skipped | **27 / 1 / 0** (`tier0_after.txt`) |
| failure | `test_learn_quiz_formats_real_but_start_honest` — pre-existing at base (slice 168), unchanged |

### Combined proof run — guard + tier0 + the 13 pin-test files + the 2 whitelabel files, one process, both orders

Files: `test_lazy_constants_guard.py`,
`test_ten_packages_tier0.py`, `test_portfolio.py`,
`test_legal_standalone.py`, `test_whitelabel.py`,
`test_travel_whitelabel_failures.py`, `test_challenges.py`,
`test_competitor.py`, `test_guardrails.py`,
`test_price_watchers.py`, `test_saved_search.py`,
`test_travel_tracking.py`, `test_whatsapp_cost.py`,
`test_medusa.py`, `test_leads.py`, `test_gapfix_camel.py`,
`test_drafts.py` (17 files, 474 tests).

| | guard first (`combined_first_final.txt`) | guard last (`combined_last_final.txt`) |
|---|---|---|
| collected | 474 | 474 |
| passed / failed / skipped | **470 / 4 / 0** | **470 / 4 / 0 — identical** |
| failures | quiz (pre-existing) + 3× `test_gapfix_camel.py` | same 4 |

The guard passes in both orders — the freeze trap is an
order-dependent combined-run failure, and the guard is green
whether it runs before or after the files it guards. The 3
`test_gapfix_camel` failures are **pre-existing at base, unrelated
to the guard**, proven the slice-116/120/136/146–149 way: alone at
base 34 tests, 31/3 (`camel_alone_before.txt`, pristine-base
extraction) vs alone after 34 tests, 31/3
(`camel_alone_after.txt`) — identical failure names in all runs.
Cause: the chart rung reads `'pil'` where the test expects
`'matplotlib'` (matplotlib is not installed in this cell, so the
PIL fallback rung serves). Left as-is: not a freeze-trap
consequence, and this slice changes only the guard.

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine-base extraction) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** | **248 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | same test (message `site_error` this run — same live-unavailable skip, same count) |

### Ruff on the new guard file

No base blob exists for a new file. First ruff run: **6 errors**
(B905 `zip()` without `strict=`; SIM102 ×2; SIM114 ×3) — all
fixed in the guard file, after which ruff is clean
(`ruff_guard_after.txt`: "All checks passed!"). For calibration:
the neighbouring guard files `test_nie_guard.py` and
`test_slice141_dynamic_imports.py` are ruff-clean (0 errors), while
`test_no_direct_clock.py` carries 2 pre-existing errors and
`test_ten_packages_tier0.py` 1 pre-existing I001 (slice 168) — the
guard file meets the clean-guard norm. No other file was touched,
so there is nothing else to compare.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s169/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s169/tmp`.

- Exit code: **0**, single attempt, ~307 s (~5.1 min, 03:12:08 →
  03:17:15 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 72.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–168. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s169/doctor.log`.

## Real-home note

Real-home snapshot before the first guard run vs after all runs
(`realhome_before.txt` / `realhome_after.txt`, 8,142 files):
3 files added (`failures/marketing.json`, `failures/social.json`,
`failures/triggers.json`), 3 removed (`failures/legal.json`,
`shared/claims.db-shm`, `shared/claims.db-wal` — sqlite sidecars
that come and go), 11 mtime-changed (incl.
`legal/portfolio.db`, `triggers/saved_search.db`,
`failures/{agency,agents.apkforge,games,games.engine,
media-download-failures,tools.registry}.json`,
`planning/world_graph.db`, `agents/identities.db-shm`,
`cache/needs_brain_v1.json`).

All of these are organ-run artifacts, not guard artifacts: the
guard's subprocess runs under a sacrificial HOME (proven by the
probes: zero files created), and its in-process leg only imports
the 15 modules and reads path strings — it never constructs a
store, opens a database, or calls a failure recorder. The changed
paths are exactly the ones the combined/neighbour organ files
write (failure-recording tests in the marketing/social/triggers/
games/agency files; the bare-store legal/triggers tests — the
same pre-existing shape slice 168 documented for `portfolio.db`).
One movement to record: `legal/portfolio.db` grew 32,768 →
49,152 bytes during the organ runs (slice 168 saw mtime move with
size unchanged); the bare-store organ tests write rows to the
real-home store when `NM_HOME` is unset. Pre-existing, left as-is.

## Census regen

Run after the guard file was final (`regen_census.py`, slice-142
one-step, `regen.txt`): test functions 53,243 → **53,247** (+4),
test files 2,555 → **2,556**, total files 5,862 → **5,863**,
total lines 2,260,348 → **2,261,105** (+757),
`nomorals/` lines 1,471,796 (unchanged); files unchanged otherwise
(3,280 `nomorals/` files). Pasted into `README.md` (3 spots) and
`docs/SUITE_RUNTIME.md` (date/branch → 2026-12-18
`feat/games-classes-improve-slice169`) in the same commit, and
`tests/test_stale_numbers.py` passes 7/7 after regen
(`stale_after.txt`). The regen was re-run after the paste and
prints identical numbers. No `.py` file was added or removed
between regen and commit.

## Leftovers

- The guard covers future lazy constants **through the inventory
  test, with a manual pin update**: a new lazy constant (or lazy
  import, or `__getattr__` site) fails
  `test_inventory_matches_live_scan` until it is classified and
  added to `LAZY_CONSTANTS` / `LAZY_IMPORTS` in
  `tests/test_lazy_constants_guard.py` — that is the designed
  re-measure-live, re-pin flow, and the dynamic legs iterate over
  the pin, so coverage follows the pin. It is not fully automatic
  discovery; the failure message names the unpinned item and the
  file to update.
- Known static-scan limit (documented in the guard docstring): a
  plain assignment to a lazy-import name in a file that imports the
  module only via `from nomorals import <name>` with no other
  marker is the one uncovered shape. The `setattr` mechanisms —
  the realistic way a test patches something — are fully covered
  for constants and imports alike.
- `tests/test_ten_packages_tier0.py::test_learn_quiz_formats_real_but_start_honest`
  fails at base (quiz start message changed) — pre-existing,
  unrelated, untouched.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base
  in this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched.
- `~/.nomorals/legal/portfolio.db` grew 32,768 → 49,152 bytes
  during this slice's organ runs (see "Real-home note") —
  pre-existing bare-store shape, left as-is.
- `test_stale_numbers.py` is green after this slice's regen (7/7);
  the next slice that moves a census number must regen again with
  the same one-step command.

## Files changed

- `tests/test_lazy_constants_guard.py` (new) — the guard: 4 tests,
  live-scan inventory + static freeze-site scan + in-process
  `__dict__` leg + fresh-interpreter laziness leg (subprocess
  `--worker` mode in the same file); ruff-clean.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen: test
  functions 53,243 → **53,247** (+4), test files 2,555 → **2,556**,
  total files 5,862 → **5,863**, total lines 2,260,348 →
  **2,261,105** (+757), `nomorals/` lines unchanged; date/branch →
  2026-12-18 `feat/games-classes-improve-slice169`.
- `docs/CAPS_SWEEP_SLICE169.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s169/` —
  `probe_freeze_spec.py` / `probe_freeze_spec.txt` (freeze spec:
  BASELINE-LAZY, FOLLOWS-NM_HOME, FROZEN-BY-MONKEYPATCH, outline
  env-following; includes the discarded first run that used the
  system python with no `_pytest`),
  `probe_after.py` / `probe_after.txt` (clean-process
  `mock.patch`-only proof, LAZY-RESTORED: True),
  `probe_all_modules.py` / `probe_all_modules.txt` (all-15-module
  subprocess shape, 3.28 s, zero failures, zero files created),
  `proto_extract.py` / `proto_extract.txt` (AST name extractor;
  CONSTANTS MATCH SLICE-168 INVENTORY: True),
  `proto_static_scan.py` / `proto_static_scan.txt` (unfiltered
  static scan: 0 freezing sites, 130 s — the pre-filter is what
  makes the guard fast),
  `run_pytest.sh` (guard + pytest runner),
  `run_pytest_base.sh` (same, for the pristine-base extraction),
  `getattr_sites.txt` (32 sites, re-derived),
  `realhome_before.txt` / `realhome_after.txt` /
  `realhome_diff.txt` (real-home snapshot + diff),
  `guard_alone.txt` / `.xml` (first version, 3/1 — the nested-class
  miss), `guard_alone2.txt` / `.xml` (4/4, pre-ruff),
  `guard_alone_final.txt` / `.xml` (4/4, final file),
  `tier0_after.txt` / `.xml` (28: 27/1/0),
  `combined_guard_first.txt` / `.xml` (474: 470/4, pre-ruff),
  `combined_first_final.txt` / `.xml` (474: 470/4),
  `combined_last_final.txt` / `.xml` (474: 470/4),
  `camel_alone_after.txt` / `.xml` (34: 31/3),
  `camel_alone_before.txt` / `.xml` (34: 31/3, base extraction),
  `neighbours_before.txt` / `.xml` (249: 248/0/1, base extraction),
  `neighbours_after.txt` / `.xml` (249: 248/0/1),
  `freeze-wt/` (base extraction for the freeze proof),
  `freeze_A.txt` / `.xml` + `freeze_A2.txt` / `.xml` (2 failed, 2
  passed — both dynamic legs name the frozen constant),
  `freeze_B.txt` / `.xml` (1 failed, 3 passed — static leg names
  the patch site), `freeze_clean.txt` / `.xml` +
  `freeze_clean2.txt` / `.xml` (4 passed),
  `ruff_guard.txt` (6 errors, pre-fix),
  `ruff_guard_after.txt` (clean),
  `regen_preview.txt` / `regen.txt` (live census numbers),
  `stale_after.txt` / `.xml` (7/7),
  `doctor.log` (exit 0, ~307 s, single attempt),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome` (sacrificial probe home),
  `tmp/` (pytest TMPDIR).
