# Caps sweep — slice 167: triggers saved-search default DB honours NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ, and
slices 161–166 worked it down one organ at a time until only this one
remained: `triggers/saved_search.py:_DEFAULT_DB` was
`~/.nomorals/triggers/saved_search.db` regardless of `NM_HOME`, so a
default `SavedSearchStore()` — and the `/watch` chat drive, the
`__saved_search_tick__` tool job and `register_saved_search` with no
store, which all construct it bare — read/wrote the REAL home even in
an isolated-home drive. This slice fixes the defect at its cause, in
the exact slice-160/161/162/163/164/165/166 shape: the one frozen
triggers default now resolves lazily through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`), at
construction time instead of import time. One new test pins the
behaviour. No other organ was touched.

**The slice-160 list is now fully closed.** Slice 160's leftover list
was: legal, commerce, health, marketing ×2, matching ×2, social ×2,
travel ×2, triggers. Coverage by slice: 160 legal
(`legal/portfolio.py`, `legal/regulatory.py`), 161 commerce, 162
health, 163 marketing ×2, 164 matching ×2, 165 social ×2, 166 travel
×2, 167 triggers (`triggers/saved_search.py`). Every organ on the
list is now fixed; nothing on that list remains.

Worktree `~/workspace/nomorals-2.0-gc-s167`, base `5c2edf66`
(slice 166 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161).
`TMPDIR=~/workspace/cap-sweep-scratch/s167/tmp`. All probes used a
sacrificial `HOME` plus an isolated `NM_HOME` so no probe touches
the real home (the real `~/.nomorals/triggers/` was snapshotted
before/after every probe: untouched by every probe —
`saved_search.db` still 32768 bytes throughout; see "Real-home
note" below for the mtime-only change the organ pytest runs make).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` through
   `docs/CAPS_SWEEP_SLICE166.md` and followed their fix shape
   exactly, then mapped `nomorals/triggers/saved_search.py` in full
   and grepped the whole `nomorals/triggers/` package for hardcoded
   `~/.nomorals`, `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the module fresh and drive the default path, including a
   write (save a search + record a seen match) and the tick entry
   point.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already
   expresses the triggers sub-path (`nm_path("triggers",
   "saved_search.db")`), so it needed no extension, and no second
   home-resolution helper was invented.
4. Fixed production at the cause, added one pinning test, re-ran
   the probe (before/after), the triggers organ tests, the
   standard 9-file neighbour set, the `test_mongo_p5.py` seam
   lane, the touched test file, ruff, the census regen, and
   doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `saved_search.py:52` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/triggers/saved_search.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `saved_search.py:228` `SavedSearchStore.__init__` (`path = db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/triggers/` | **FROZEN — fixed** (`db_path or _default_db_path()`) |
| `run_saved_search_once` (bare `SavedSearchStore()`) — the `__saved_search_tick__` tool job (`tools/scheduling.py:320-321` maps the tick tool to it) | Tick sweep read/wrote the frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `register_saved_search` → `_get_store(context)` (bare when no context store) — THE boot call | Boot wiring read/wrote the frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `control_watch` (`/watch`) → `_get_store(context)` | Chat drive read/wrote the frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `register()` tool (`saved_watch`) → `_get_store(context)` | Tool drive read/wrote the frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `sources.py:90` `Path(cond["path"]).expanduser()` | A user-supplied trigger-condition path, not a default — expands the owner's own path, never a `~/.nomorals` literal | Not a violation — unchanged |
| `entity_feed.py` (`NM_HOME_ASSISTANT_URL` / `NM_HOME_ASSISTANT_TOKEN`) | Home Assistant env vars, not home-directory paths | Not a violation — unchanged |

No other hardcoded home path exists in `nomorals/triggers/` (grep:
`expanduser` / `Path.home()` / `~/.nomorals` appear only at the
sites above, plus the docstring in the new `_default_db_path()`
describing the old behaviour).

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s167/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt` — same probe plus the tick-path check);
NM_HOME-unset probe `probe_unset.py`
(`probe_unset_base.txt` / `probe_unset_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `ss._DEFAULT_DB` | `<sac-HOME>/.nomorals/triggers/saved_search.db` | `<NM_HOME>/triggers/saved_search.db` (= `nm_path("triggers", "saved_search.db")`) |
| under NM_HOME? | **False** | **True** |
| `SavedSearchStore()` + `create` + `mark_seen` | search `watch_5c899a1c` created, round-trip get ok — DB under `~` | Same shape (`watch_bfe5564e`) — DB only under NM_HOME |
| files under NM_HOME | `[]` (none) | `triggers/saved_search.db` |
| files under fake HOME | `.nomorals/triggers/saved_search.db` | `[]` (none) |

The base run proves the defect end to end: with `NM_HOME`
isolated, the default still resolved under `~` (in the real
world, the real home — here the sacrificial stand-in, so the
real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical:
`ss._DEFAULT_DB` = `<HOME>/.nomorals/triggers/saved_search.db` =
`nm_path("triggers", "saved_search.db")`. The default location is
unchanged when `NM_HOME` is unset (`ALL_SEAM_MATCH: True` in both
runs).

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import: the
default follows B, and a fresh default construction after the move
writes only under B (`watch_9c43e64b`, `triggers/saved_search.db`
under B; nothing new under A). The base probe proves the old shape
did not move: the default stayed under `~` while `nm_path`
followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch.object(ss, "_DEFAULT_DB", <tmp>)` still wins
(patched read returns the tmp path, construction creates the
patched file, patch exit restores the lazy default — the default
then follows the then-current `NM_HOME=B`); a plain `setattr` on
`ss._DEFAULT_DB` likewise; `del ss._DEFAULT_DB` restores the lazy
default (reads the then-current `NM_HOME=A`). At base the `del`
raises `AttributeError` (no PEP 562 yet) — the after-run is the
first place `del` restores laziness. No test patch site for this
constant exists in the tree (grep: none), but the hook keeps the
slice-160 shape so any future patch site keeps working.

### Case 5 — explicit args win (after only)

`SavedSearchStore(db_path=<explicit>)` creates the explicit file;
it is not the default. (Same at base.)

### Tick path (after only)

`run_saved_search_once()` — the `__saved_search_tick__` job —
returns `{'ok': True, 'alerts': [], 'count': 0, 'matches': 0,
'digests': 0}` with the DB only under the isolated NM_HOME and
nothing under the fake HOME.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` was a module-level constant evaluated at import
  time (`os.path.expanduser("~/.nomorals/triggers/saved_search.db")`,
  `saved_search.py:52`), consumed as the fallback at
  `saved_search.py:228`. Import-time evaluation is the cause: no
  later `NM_HOME` change can move it. The fix therefore had to be
  "resolve lazily via the seam", not "recompute at import".
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. `triggers` importing
  `core.paths` is layer-clean — the package already imports
  `..core.logging_setup`, and `test_layering.py` is still green
  in the neighbour set — and `core/paths.py` imports only
  `os`/`pathlib`, so no cycle. The seam already expresses the
  triggers sub-path, so it needed no extension, and no second
  home-resolution helper was invented.
- Consumers of the constant (tree-wide grep): only the store
  constructor itself. No test patch site exists for it.
- The store/chat/tick paths touch the DB only through the
  resolved path — no behaviour change beyond the path (probe:
  create / get / seen / tick shapes identical before/after).

## The freeze trap — no site to convert on this organ

Slice 166's genuine finding applies here by prevention, not by
repair: `monkeypatch.setattr` on a PEP 562 lazy constant, and
manual save/restore of the constant, write the captured lazy
value back as a permanent real attribute, freezing the constant
for the rest of the process. `mock.patch` does NOT have this
hazard (it checks `__dict__` and deletes on exit). In this
slice no patch site on this module's constant exists in the
test tree at all — the grep over `tests/` for
`saved_search.*_DEFAULT_DB` / `monkeypatch.setattr` /
save-restore on it returns nothing — so nothing was converted.
The new pin test only READS the constant (never patches it),
and the `_default_db_path()` docstring states the `mock.patch`
rule so the next patch site uses it. The tree-wide audit of
such sites on OTHER organs' lazy constants (notably
`tests/test_ten_packages_tier0.py::_tmp_dbs` on the legal
constants from slice 160) is a separate follow-up — recorded
in leftovers, not sprawled into here.

## What changed

| File | Change |
|---|---|
| `nomorals/triggers/saved_search.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("triggers", "saved_search.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160–166); `__init__` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. The docstring on `_default_db_path()` states the `mock.patch`-only rule for patch sites. |
| `tests/test_saved_search.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → default resolves under it; default construction + create + mark_seen round-trip only there; explicit `db_path` wins; defaults unchanged when `NM_HOME` is unset. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,242 → **53,243** (+1 new test), total lines 2,260,283 → **2,260,337**, `nomorals/` lines 1,471,772 → **1,471,796**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice167`. |
| `docs/CAPS_SWEEP_SLICE167.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new test — fail-on-base verified

The new test was run in a pristine base extraction
(`git archive 5c2edf66`, `~/workspace/cap-sweep-scratch/s167/base-wt`,
only the new test file copied in): it FAILS there (the default
resolves to `/home/hatch/.nomorals/triggers/saved_search.db` —
the REAL home — not the tmp `NM_HOME`) and PASSES after the fix
(`newtest_base.txt` / `newtest_after.txt`). The base run fails
on the first assertion, before any store construction, so it
writes nothing to the real home.

## Before / after

### Triggers organ tests (7 files)

Every test file importing `nomorals.triggers.saved_search`
(enumerated from the tree): `test_saved_search.py`,
`test_triggers_saved_search_failures.py`,
`test_triggers_standalone.py`, `test_triggers_sweep.py`,
`test_scheduler_registrars.py`, `test_scheduler_unification.py`,
`test_no_direct_clock.py`. `test_mongo_p5.py` also imports it
and is run separately as the seam lane below.

| | before | after (final) |
|---|---|---|
| collected | 206 | **207** (+1 new test) |
| passed / failed / skipped | 205 / 1 / 0 | **206 / 1 / 0 — same 1 pre-existing failure, failure set identical** |

The 1 failure is pre-existing at base, same test name before and
after (verified by diffing the FAILED lists:
`FAILURE-SETS-IDENTICAL`):
`test_no_direct_clock.py::test_no_direct_clock_reads_grow`
(`tests/test_portfolio.py: 10 direct clock reads, above baseline
9`) — a static scan of the whole `tests/` tree, unrelated to
home paths and untouched in this slice (the clock ratchet pin is
off-limits by the slice brief). The new pin test passes in the
combined after-run (checked in `triggers_after.xml`), so no
freeze-trap interaction: no patch site on this constant exists
to freeze it.

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / 0 / 1 | **248 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

### Triggers seam lane — `test_mongo_p5.py`

| | before (base extraction) | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

### Own / touched test files (full-file counts)

| file | before | after |
|---|---|---|
| `tests/test_saved_search.py` | 30, 0 failures | **31, 0 failures** (+1 pin) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

2 files (1 production + 1 test), base blobs via `git show` piped
through ruff with the repo config (slice-161/162/163/164/165/166
lesson — compared against the base blob under the same config,
not just the worktree before-run):

- Before (base blobs): **4 errors** (F401 ×2, I001 ×1, F841 ×1 —
  all in the test file, all pre-existing).
- After: **4 errors — identical set, none on any changed line**.
- The production file is clean before and after. No new F822:
  `_DEFAULT_DB` is not in `saved_search.py`'s `__all__`, so
  unlike slice 166's `TRIP_VAULT_DIR` there is no PEP 562
  `__all__` artifact here. No new SIM300: the pin test binds
  the unset value to a lowercase local first (slice-166 lesson).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s167/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s167/tmp`.

- Exit code: **0**, single attempt, ~416 s (~6.9 min, 01:40:35 →
  01:47:31 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 72.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–166. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s167/doctor.log`.

## Real-home note

Every probe in this slice ran with a sacrificial `HOME` plus an
isolated `NM_HOME`, and the real `~/.nomorals/triggers/` was
snapshotted before/after each probe: no probe created or modified
anything there (`saved_search.db` stayed 32768 bytes, 2026-12-12
through every probe). The organ pytest runs are a different
matter: they run with the real environment (no `NM_HOME`), and
`test_scheduler_unification.py::test_saved_search_registers_on_canonical`
calls `register_saved_search` with no store and a context whose
`extras` carry no `saved_search_store`, so `_get_store` constructs
a bare `SavedSearchStore()` — at base AND after the fix, because
with `NM_HOME` unset the default location is unchanged by design.
That test updated only the mtime of the pre-existing real-home
file (01:21:10 during the baseline organ run, 01:30:33 during
the after organ run; size 32768 throughout, no new files, no
rows added). It is the same pre-existing shape as slice 160's
`test_portfolio.py::test_control_contracts_track_done` note:
left as-is, not this slice's defect.

## Leftovers

- **The slice-160 list is closed** (see the top of this doc):
  legal (160), commerce (161), health (162), marketing ×2 (163),
  matching ×2 (164), social ×2 (165), travel ×2 (166),
  triggers (167). No organ from that list remains.
- `nomorals/tools/` files with their own `~/.nomorals` fallbacks
  (noted in slices 161/162) remain outside this slice's scope.
- The freeze trap is general: any `monkeypatch.setattr` or
  manual save/restore patch on a PEP 562 lazy constant freezes
  it at the captured value for the rest of the process. The
  known other site is `tests/test_ten_packages_tier0.py::_tmp_dbs`
  (`monkeypatch.setattr` on the legal `_DEFAULT_DB`s from slice
  160). Auditing and converting every such site tree-wide is a
  follow-up, not this slice's defect.
- `test_no_direct_clock.py::test_no_direct_clock_reads_grow`
  fails at base (`test_portfolio.py`: 10 direct clock reads vs
  baseline 9) — pre-existing, unrelated, untouched (the clock
  ratchet pin is off-limits).
- `test_scheduler_unification.py::test_saved_search_registers_on_canonical`
  constructs a bare store with `NM_HOME` unset and so touches
  the real-home DB's mtime on every organ run (see "Real-home
  note") — pre-existing, left as-is.
- `test_stale_numbers.py` is green after this slice's regen
  (7/7); it was green at base too (slice 166's regen at this
  base, `5c2edf66`), and only the new test's count move made a
  regen necessary. The next slice that moves a census number
  must regen again with the same one-step command. (Note: it
  fails in the `base-wt/` extraction only because that
  extraction carries the copied-in new test file, which moves
  the counts by +1 against the base README — an artifact of
  the fail-on-base setup, not a base property.)

## Files changed

- `nomorals/triggers/saved_search.py` — lazy default DB via `nm_path`
  + PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `tests/test_saved_search.py` — 1 new NM_HOME pinning test.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE167.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s167/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit
  + tick path),
  `probe_unset.py` / `probe_unset_base.txt` /
  `probe_unset_after.txt` (NM_HOME-unset case),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_unset.txt` /
  `realhome_after_organ_before.txt` /
  `realhome_after_probe_after.txt` /
  `realhome_after_organ_after.txt`
  (real-home snapshots — probes untouched; organ runs mtime-only,
  see "Real-home note"),
  `triggers_files.txt` (7-file organ set),
  `triggers_before.txt` / `triggers_before.xml` (206: 205/1/0),
  `triggers_after.txt` / `triggers_after.xml` (207: 206/1/0,
  failure set identical),
  `fail_before.txt` / `fail_after.txt` (FAILED list diffs —
  identical),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.txt` / `mongo_before.xml` (478: 10/0/468, base
  extraction),
  `mongo_after.txt` / `mongo_after.xml` (478: 10/0/468, identical),
  `newtest_after.txt` / `newtest_after.xml` (pin passes),
  `newtest_base.txt` / `newtest_base.xml` (pin fails on base),
  `ruff_base_stdin.txt` (base blobs: 4 errors),
  `ruff_after.txt` (after: 4 errors, identical),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~416 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome*` + `nmhome*` (sacrificial probe/pytest homes),
  `base-wt/` (pristine-base extraction at `5c2edf66` used for the
  fail-on-base and mongo-before checks), `tmp/` (pytest TMPDIR).
