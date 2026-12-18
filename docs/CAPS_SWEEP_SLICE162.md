# Caps sweep — slice 162: health default DBs honour NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`health/challenges.py:_DEFAULT_DB` was
`~/.nomorals/health/challenges.db` regardless of `NM_HOME`, so a
default `ChallengeStore()` — and the `/challenge` chat drive, which
constructs it bare — read/wrote the REAL home even in an
isolated-home drive. This slice fixes the defect at its cause, in
the exact slice-160/161 shape: the default DB path now resolves
lazily through the repo's existing home-resolution seam
(`nomorals/core/paths.py`, `nm_path`), at construction time instead
of import time. The same-shape violations in the same organ family
(`coach._history_path`, `drift`'s default, `health_db_path`'s
fallback, `training._store_path`, `form._store_path`,
`nutrition._nutrition_db_path` — all hardcoding `~/.nomorals` via
`expanduser` / `Path.home()` and ignoring `NM_HOME`) are fixed in
the same slice; two new tests pin the behaviour, and one existing
test whose assertion pinned the frozen default is updated to the
seam. No other organ was touched.

Worktree `~/workspace/nomorals-2.0-gc-s162`, base `ec23cc71` (slice
161 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run — see the
editable-install trap in slice 161). `TMPDIR=~/workspace/cap-sweep-scratch/s162/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` so no run touches the real home (the real
`~/.nomorals/health/` was snapshotted before/after every probe and
run: untouched throughout — `challenges.db` still 2026-12-18 17:19,
`coach.db` still 2026-12-12 07:21, `drift.db` still 2026-12-10
06:11, `form.db` still 2026-12-10 08:06, `timeline.db` still
2026-12-15 04:38, `training.db` still 2026-12-14 21:01).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` and
   `docs/CAPS_SWEEP_SLICE161.md` and followed their fix shape
   exactly, then mapped `nomorals/health/challenges.py` in full and
   grepped the whole `nomorals/health/` package for hardcoded
   `~/.nomorals`, `Path.home()`, `os.path.expanduser` defaults.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home), import
   the health modules fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already expresses
   every health sub-path (`nm_path("health", "challenges.db")`,
   etc.), so it needed no extension, and no second home-resolution
   helper was invented.
4. Fixed production at the cause, added two pinning tests, updated
   one test whose assertion pinned the frozen default, re-ran the
   probe (before/after), the health organ tests, the standard 9-file
   neighbour set, `test_mongo_p5.py`, the touched test files, ruff,
   the census regen, and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `challenges.py:34` `_DEFAULT_DB` (import-time `expanduser("~/.nomorals/health/challenges.db")`) | Frozen at import | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`) |
| `ChallengeStore.__init__` (`:240`, `db_path or _DEFAULT_DB`) | Default construction created the DB under `~/.nomorals/health/` | **FROZEN — fixed** by the lazy default |
| `_store(context)` (chat drive, `: ~1020`) | Constructs `ChallengeStore()` bare → frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `coach.py:780` `HealthCoach._history_path()` (call-time `expanduser("~/.nomorals/health/coach.db")`) | Ignored `NM_HOME` on every call | **FROZEN — fixed** (`str(nm_path("health", "coach.db"))`) |
| `drift.py:349` `DriftMonitor.__init__` (`Path.home() / ".nomorals" / "health" / "drift.db"`) | Default construction created `drift.db` under `~` | **FROZEN — fixed** (`nm_path("health", "drift.db")`) |
| `timeline.py:81` `health_db_path()` fallback (`Path.home() / ".nomorals" / "health" / "timeline.db"`) | Ignored `NM_HOME` when `NM_HEALTH_DB` unset | **FROZEN fallback — fixed** (`nm_path("health", "timeline.db")`); `NM_HEALTH_DB` override still wins first, unchanged |
| `training.py:553` `_store_path(path)` (call-time `expanduser("~/.nomorals/health/training.db")`) | Ignored `NM_HOME` | **FROZEN — fixed** (`str(nm_path("health", "training.db"))`) |
| `form.py:976` `_store_path()` (`NOMORALS_HOME` or `expanduser("~/.nomorals")`) | Honoured legacy `NOMORALS_HOME`, ignored `NM_HOME` | **FROZEN — fixed** (`NOMORALS_HOME` still wins when set, else `str(nm_home())`) |
| `nutrition.py:499` `_nutrition_db_path()` (same shape as form) | Honoured legacy `NOMORALS_HOME`, ignored `NM_HOME` | **FROZEN — fixed** (same shape as form) |
| `limits.py:43` | Docstring only (`NM_HEALTH_DB` default documented as `~/.nomorals/health/timeline.db` — still true when `NM_HOME` is unset) | Not a violation — unchanged |
| `timeline.py:82` `Path(override).expanduser()` | The `NM_HEALTH_DB` override path — a caller-supplied path, `expanduser` is correct there | Not a violation — unchanged |

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s162/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`).

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `challenges._DEFAULT_DB` | `<sac-HOME>/.nomorals/health/challenges.db` | `<NM_HOME>/health/challenges.db` (= `nm_path("health", "challenges.db")`) |
| under NM_HOME? | **False** | **True** |
| `ChallengeStore()` + `create_challenge` + `checkin` | `ch_f2bdb45f` created, checkin 1, streak 1 — DB file created under `~` (`challenges.db` under sac-HOME), nothing under NM_HOME | Same shape (`ch_4f8fa4d6`, checkin 1, streak 1) — DB created under NM_HOME only; files under HOME: `[]` |
| `coach._history_path()` | `<sac-HOME>/.nomorals/health/coach.db` | `<NM_HOME>/health/coach.db` |
| `DriftMonitor()` default DB | `<sac-HOME>/.nomorals/health/drift.db` (file created) | `<NM_HOME>/health/drift.db` (file created) |
| `health_db_path()` | `<sac-HOME>/.nomorals/health/timeline.db` | `<NM_HOME>/health/timeline.db` |
| `training._store_path('')` | `<sac-HOME>/.nomorals/health/training.db` | `<NM_HOME>/health/training.db` |
| `form._store_path()` | `<sac-HOME>/.nomorals/health/form.db` | `<NM_HOME>/health/form.db` |
| `nutrition._nutrition_db_path()` | `<sac-HOME>/.nomorals/health/nutrition.db` | `<NM_HOME>/health/nutrition.db` |

The base run proves the defect end to end: with `NM_HOME`
isolated, every health default still resolved under `~` (in the
real world, the real home — here the sacrificial stand-in, so the
real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical for all seven paths:
`challenges._DEFAULT_DB` =
`<HOME>/.nomorals/health/challenges.db` =
`nm_path("health", "challenges.db")`, and likewise
`coach.db`, `drift.db`, `timeline.db`, `training.db`, `form.db`,
`nutrition.db` under `<HOME>/.nomorals/health/`. The default
location is unchanged when `NM_HOME` is unset.

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import: all
seven defaults follow B, not A (`ch._DEFAULT_DB`,
`coach._history_path()`, `health_db_path()`,
`training._store_path('')`, `form._store_path()`,
`nutrition._nutrition_db_path()`), and a fresh
`ChallengeStore()` after the move creates its DB only under B
(`['<B>/health/challenges.db']`; files under A from that store:
`[]`). The base probe proves the old shape did not move:
`_DEFAULT_DB` and every call-time path stayed under `~` while
`nm_path` followed the moved home.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.health.challenges._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction
creates the patched file, patch exit restores the lazy default);
a plain `setattr` likewise; `del` restores the lazy default. No
test patch site for this module exists in the tree (grep: none —
the only `_DEFAULT_DB` patch sites are the legal ones in
`test_ten_packages_tier0.py`), but the hook keeps the slice-160
shape so any future patch site keeps working.

### Case 5 — explicit db_path wins (after only)

`ChallengeStore(db_path=<explicit>)` creates the explicit file;
it is not the default. Unchanged behaviour, proven, not assumed.

### Overrides keep precedence (after only)

- `NM_HEALTH_DB` set → `health_db_path()` returns it, not the
  seam path.
- `NOMORALS_HOME` set → `form._store_path()` and
  `_nutrition_db_path()` return `<NOMORALS_HOME>/health/…`,
  while the other five paths still follow `NM_HOME`; removing
  `NOMORALS_HOME` returns form/nutrition to the seam path.
  Preserving `NOMORALS_HOME` first is deliberate: it is a legacy
  home var other organs and tests already use (audio, film,
  planning, `tools/*_standalone`); dropping it would change
  behaviour for existing callers, and `NM_HOME` is now honoured
  whenever it is unset.

## Diagnosis — the seam, and why this shape

- `challenges._DEFAULT_DB` was a module-level constant evaluated
  at import time (`os.path.expanduser("~/.nomorals/health/challenges.db")`,
  `challenges.py:34`), consumed as the fallback at `:240`
  (`self._db_path = db_path or _DEFAULT_DB`). Import-time
  evaluation is the cause: no later `NM_HOME` change can move it.
  The fix therefore had to be "resolve lazily via the seam", not
  "recompute at import".
- The other six paths were call-time but hardcoded the same
  `~/.nomorals` literal (or `Path.home() / ".nomorals"`), so they
  ignored `NM_HOME` on every call — the same root cause one layer
  down. Each now calls the seam at call time.
- The seam is `nomorals/core/paths.py`: `nm_home()` reads
  `NM_HOME` at call time (default `~/.nomorals`),
  `nm_path(*parts)` joins under it. Health (L5) importing
  `core.paths` (L1) is layer-clean, and `core/paths.py` imports
  only `os`/`pathlib`, so no cycle. The seam already expresses
  every health sub-path, so it needed no extension — and no
  second home-resolution helper was invented in the health
  package.
- Consumers of `_DEFAULT_DB` (tree-wide grep): only
  `challenges.py` itself. No test patch site exists.
- The streak lifecycle / check-in / freeze code paths touch the DB
  only through `self._db` / `self._port`, both fed by the resolved
  `self._db_path` — no behaviour change beyond the path (probe:
  create + checkin + streak identical before/after).

## What changed

| File | Change |
|---|---|
| `nomorals/health/challenges.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("health", "challenges.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slices 160/161); `__init__` uses `db_path or _default_db_path()`; `from ..core.paths import nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/health/coach.py` | `_history_path()` → `str(nm_path("health", "coach.db"))`; `from ..core.paths import nm_path` added. |
| `nomorals/health/drift.py` | `__init__` default → `nm_path("health", "drift.db")`; `from ..core.paths import nm_path` added. |
| `nomorals/health/timeline.py` | `health_db_path()` fallback `Path.home() / ".nomorals" / "health" / "timeline.db"` → `nm_path("health", "timeline.db")`; `from ..core.paths import nm_path` added. `NM_HEALTH_DB` override untouched. |
| `nomorals/health/training.py` | `_store_path()` → `path or str(nm_path("health", "training.db"))`; `from ..core.paths import nm_path` added. |
| `nomorals/health/form.py` | `_store_path()` base `os.environ.get("NOMORALS_HOME", expanduser("~/.nomorals"))` → `os.environ.get("NOMORALS_HOME") or str(nm_home())`; `from ..core.paths import nm_home` added. |
| `nomorals/health/nutrition.py` | `_nutrition_db_path()` — same shape as form; `from ..core.paths import nm_home` added. |
| `tests/test_challenges.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → default resolves under it; construction + check-in write only there; explicit `db_path` wins; default unchanged when `NM_HOME` is unset. |
| `tests/test_health_standalone.py` | New `test_health_default_dbs_honour_nm_home`: same pin for the other six defaults (paths + default construction writes only under the isolated home); `NM_HEALTH_DB` override and `NOMORALS_HOME` precedence preserved; defaults unchanged when `NM_HOME` is unset. |
| `tests/test_health_timeline.py` | `test_db_path_owner_scoped`: the old `".nomorals" in str(p)` assertion pinned the frozen default and fails under an isolated `NM_HOME` (proven: it was the one new failure in the first after-run, and it fails on base only in the sense that the new assertion fails there — see below). It now asserts the seam path (`p == nm_path("health", "timeline.db")`) plus the original intent (`"health"` in the path, no `"community"`). No assertion weakened: the seam equality is strictly stronger than the old substring check. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,226 → **53,228** (+2 new tests), total lines 2,259,480 → **2,259,608**, `nomorals/` lines 1,471,520 → **1,471,542**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice162`. |
| `docs/CAPS_SWEEP_SLICE162.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

Both new tests were run in a pristine base extraction
(`git archive ec23cc71`, `~/workspace/cap-sweep-scratch/s162/base-wt`,
only the new test files copied in): they FAIL there
(`test_default_db_honours_nm_home` at `test_challenges.py`,
`test_health_default_dbs_honour_nm_home` at
`test_health_standalone.py:279` — every default resolves under
`~`, not the tmp `NM_HOME`) and PASS after the fix
(`newtests_base.txt` / `newtests_after.txt`). The updated
`test_db_path_owner_scoped` likewise FAILS on base under the
isolated-`NM_HOME` env (`timeline_test_base.txt`) and PASSES after
(full `test_health_timeline.py`: 31 tests, 0 failures,
`timeline_after.txt`).

## Before / after

### Health organ tests (23 files)

`test_challenges.py`, `test_health_challenges_failures.py`,
`test_health_coach.py`, `test_health_coach_failures.py`,
`test_health_drift_failures.py`, `test_gapfix_health_drift.py`,
`test_health_form_failures.py`, `test_health_nutrition_failures.py`,
`test_health_patterns_failures.py`, `test_health_previsit_failures.py`,
`test_health_standalone.py`, `test_health_sweep.py`,
`test_health_timeline.py`, `test_health_timeline_failures.py`,
`test_health_training_failures.py`,
`test_gapfix_health_interventions.py`, `test_group_health.py`,
`test_drift.py`, `test_form_coach.py`, `test_nutrition.py`,
`test_training_plans.py`, `test_previsit.py`,
`test_mood_patterns.py`.

| | before | after |
|---|---|---|
| collected | 542 | **544** (+2 new tests) |
| passed / failed / skipped | 541 / 1 / 0 | **543 / 1 / 0 — identical failure** |

The 1 failure is pre-existing at base, same test before and
after: `test_gapfix_health_drift.py::test_ensure_is_idempotent`
(fake-scheduler state: `already_scheduled True != False` —
reproduces alone at base, `drift_single_before.txt`, unrelated to
health DB paths). An intermediate after-run showed a second
failure (`test_health_timeline.py::test_db_path_owner_scoped`) —
that was the frozen-default assertion described above, fixed by
updating the test to the seam; the final after-run
(`health_after2.txt` / `.xml`) is back to the single pre-existing
failure.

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

### Health-challenges seam lane — `test_mongo_p5.py`

| | before (base extraction) | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

### Own / touched test files

| file | before | after |
|---|---|---|
| `tests/test_challenges.py` + `tests/test_health_standalone.py` (full files, new tests) | — | new tests pass (`newtests_after.txt`) |
| `tests/test_health_timeline.py` (full file, updated test) | — | **31 tests, 0 failures** (`timeline_after.txt`) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

10 files (`nomorals/health/challenges.py`,
`nomorals/health/coach.py`, `nomorals/health/drift.py`,
`nomorals/health/timeline.py`, `nomorals/health/training.py`,
`nomorals/health/form.py`, `nomorals/health/nutrition.py`,
`tests/test_challenges.py`, `tests/test_health_standalone.py`,
`tests/test_health_timeline.py`):

- Before (9 files; `test_health_timeline.py` checked separately
  via its base blob): **42 errors**, all pre-existing (UP037 ×7,
  F401 ×7, E702 ×7, I001 ×5, B007 ×4, B905 ×3, UP035 ×2, SIM105
  ×2, SIM222 ×1, F841 ×1, F821 ×1, E741 ×1, E402 ×1).
- After: **42 errors, identical code multiset** — nothing new
  (line numbers shifted by the added lines only).
- `test_health_timeline.py` alone: base blob **1 error** (SIM115,
  pre-existing `open()` without a context manager), after **1
  error** (same SIM115, line shifted 184 → 190). The base blob
  checked outside the repo also shows an I001 that disappears
  inside the repo — a ruff-config location artifact, not a real
  difference (verified by checking the base blob copied into the
  repo: 1 error, SIM115 only). Nothing new on any changed line.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s162/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s162/tmp`.

- Exit code: **0**, single attempt, ~244 s (~4.1 min, ~22:04 →
  ~22:08 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 74.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–161. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s162/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs
  (slice 160's list, minus health now done:
  `marketing/competitor.py`, `marketing/guardrails.py`,
  `matching/batches.py`, `matching/questionnaire.py`,
  `social/profiles.py`, `social/voice_notes.py`,
  `travel/watchers.py`, `travel/whitelabel.py`,
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- `tools/health_standalone.py` and other `nomorals/tools/` files
  use `NOMORALS_HOME` / `~/.nomorals` fallbacks of their own —
  outside this slice's `nomorals/health/` scope; same fix shape
  applies there.
- `nomorals/health/limits.py` docstring still documents the
  timeline default as `~/.nomorals/health/timeline.db` — true
  when `NM_HOME` is unset; a doc touch-up noting the seam is
  optional follow-up, not a defect.
- `tests/test_gapfix_health_drift.py::test_ensure_is_idempotent`
  fails at base (fake-scheduler state) — pre-existing, unrelated,
  untouched.
- `test_stale_numbers.py` was failing at base (stale census) and is
  green after this slice's regen; the next slice that moves a census
  number must regen again with the same one-step command.

## Files changed

- `nomorals/health/challenges.py` — lazy default DB via `nm_path` +
  PEP 562 `__getattr__` for `_DEFAULT_DB`.
- `nomorals/health/coach.py`, `nomorals/health/drift.py`,
  `nomorals/health/timeline.py`, `nomorals/health/training.py`,
  `nomorals/health/form.py`, `nomorals/health/nutrition.py` — same
  organ-family defaults via the seam (`NOMORALS_HOME` precedence
  kept for form/nutrition, `NM_HEALTH_DB` override kept for the
  timeline).
- `tests/test_challenges.py`, `tests/test_health_standalone.py` — 2
  new NM_HOME pinning tests.
- `tests/test_health_timeline.py` — `test_db_path_owner_scoped`
  updated from the frozen-default substring to the seam path.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE162.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s162/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit
  + overrides + unset),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` (real-home snapshots —
  untouched),
  `health_before.txt` / `health_before.xml` (542: 541/1/0),
  `health_after.txt` / `health_after.xml` (544: 543/2/0 —
  intermediate run, superseded by the timeline-test fix),
  `health_after2.txt` / `health_after2.xml` (544: 543/1/0, final),
  `drift_single_before.txt` (pre-existing failure alone at base),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.xml` / `mongo_before.txt` (478: 10/0/468, base
  extraction), `mongo_after.xml` / `mongo_after.txt` (478:
  10/0/468, identical),
  `newtests_after.txt` / `newtests_after.xml` (2 new tests pass),
  `newtests_base.txt` / `newtests_base.xml` (2 new tests fail on
  base), `timeline_after.txt` / `timeline_after.xml` (31: 31/0/0),
  `timeline_test_base.txt` (updated test fails on base),
  `ruff_before.txt` (9 files: 42 errors),
  `ruff_after.txt` (9 files: 42 errors, identical codes),
  `test_health_timeline_base.py` (base blob; 1 SIM115 error),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (see Boot check),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome/` + `nmhome/` (sacrificial pytest/probe homes),
  `base-wt/` (pristine-base extraction at `ec23cc71` used for the
  fail-on-base checks), `tmp/` (pytest TMPDIR).
