# Caps sweep — slice 179: the group-trips default leaves the legacy `.devon` home

## What this slice did

The slices 165/166 leftover: `nomorals/travel/groups.py:71`
`_DEFAULT_DIR` was `Path.home() / ".devon" / "community" /
"group_trips"`, evaluated once at import time — the `.devon`
home, not `.nomorals`, frozen regardless of `NM_HOME`. This
slice settles the question the leftover posed — which home the
default *should* follow — with evidence, and fixes it at the
cause in the exact slice-160/166 shape: the default is now a
lazy `_default_dir()` resolved through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`) at
construction/call time, served as a PEP 562 `__getattr__`
`_DEFAULT_DIR`, so a bare `GroupTripStore()` — and the `/gtrip`
chat drive, which constructs it bare — lands under
`$NM_HOME/community/group_trips` (default
`~/.nomorals/community/group_trips`). Classification **(c)**:
the data belongs under `NM_HOME`/`.nomorals` like the rest of
travel. One new pin test; one existing patch site re-pinned the
slice-162 way; the slice-169 lazy-constant guard pin updated
(19 → 20 names, 15 → 16 modules) in the same commit.

Worktree `~/workspace/nomorals-2.0-gc-s179`, base `3c934daa`
(slice 178 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s179/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated
`NM_HOME`; the real `~/.devon` and `~/.nomorals` were
snapshotted before/after every probe and run and are untouched
throughout (`diff homes_before.txt homes_after_tests.txt`:
identical, 8,682 files).

## Diagnosis — the home map, and why (c)

### 1. What `_DEFAULT_DIR` stores, and its only read

`_DEFAULT_DIR` is the group-trips state dir: one SQLite file
per group chat (`<sanitized group key>.db`) holding group trips,
polls, votes, expenses, payments, budgets, legs, proposals and
RSVPs — community group state, "the community namespace, never
owner tables" (module docstring). Its only production read is
`GroupTripStore.__init__` (base line 331):
`path = db_path or str(_DEFAULT_DIR / f"{gkey}.db")`. The
`__init__` reads the module global at *call* time, so
reassigning the module attribute works — which is why
`test_group_travel.py:278` could isolate it — but the `Path`
itself is built at *import* time (`Path.home()` evaluated
once), so a post-import `HOME`/`NM_HOME` move is never
followed. Callers: `control_gtrip` (base lines 1366–1374)
passes an explicit `db_path` only when
`context.settings.community_dir` is set (then
`<community_dir>/group_trips/<key>.db`); otherwise it passes
`""` and the default rules. Every other caller in the tree
(`community_impl.py:132`, all tests) passes an explicit
`db_path` — the bare default is reached exactly by the
no-`community_dir` `/gtrip` drive and by a bare
`GroupTripStore()`.

### 2. The `.devon` home is legacy, not a live home family

- There is **no `DEVON_HOME` env var and no `devon_home`
  resolver anywhere in the tree** (grep over `nomorals/`,
  `tests/`, docs). `.devon` is not a resolvable home family;
  it is a hardcoded legacy path.
- The modules that alias `failure_store.home_dir` as
  `_devon_home_dir` (`visuals/*`, `media/*`, `studio/store.py`,
  `tools/code_graph.py`) actually resolve `NM_HOME` or
  `~/.nomorals` — the name is a misnomer; the `.devon` family
  already lives under the data home.
- `Settings.home` defaults to `~/.nomorals`
  (`nomorals/core/config.py:1820`); `nm_home()` /
  `nm_path()` is the canonical seam (`NM_HOME` wins, default
  `~/.nomorals`).
- The community-family precedent is direct: slice 57 moved
  seasons — the same kind of data (community group state, same
  `community/` namespace) — out of
  `~/.devon/community/seasons` into `$NM_HOME/community/seasons`,
  and the old `.devon` location is explicitly "read-only
  legacy" (`nomorals/games/tournaments_seasons.py:213-221`,
  `nomorals/games/store_home.py`, family `"community"`).
  `control_gtrip`'s own `community_dir` override already routes
  group trips to `<community_dir>/group_trips/` — the community
  shape, not a `.devon` shape.
- The slice-165 precedent (`wa_provisioner.py:232`) does not
  save `.devon` here: that path is WhatsApp *session* state
  (`whatsapp-sessions/registry.json`), a genuinely different
  home. Group trips are community group state, not session
  state, and nothing in the tree says they belong with the
  sessions.
- History: `git log -S '_DEFAULT_DIR' -- nomorals/travel/groups.py`
  shows the constant entered this branch history in squash
  commit `e6a9545e` ("Arbitration rule (3)") with `.devon`
  baked in — it predates the NM_HOME migration (slice 57) and
  the travel seam (slices 160–166). No commit ever decided
  group trips should *stay* on `.devon`; slices 165/166 merely
  deferred it as out of seam scope. The precedent says `.devon`
  is a different home — not that a frozen `.devon` default is
  correct.

So: (a) is out — `.devon` is not the intended home, it is the
legacy one; (b) is out — the probe below shows the default is
frozen, not dynamic; **(c)** is the evidence: the data is
community group state of the same family as seasons, and the
rest of travel already honours `NM_HOME` (slice 166). A bare
`GroupTripStore()` in an isolated-`NM_HOME` drive wrote into
the real `~/.devon` — the exact leak slice 166 fixed for the
other travel defaults.

### 3. Probe evidence (base vs after)

Probe `~/workspace/cap-sweep-scratch/s179/probe_before.py`,
fresh subprocess per case (fresh import each time), worktree
guard asserted on every run. `probe/` = base runs,
`probe_after/` = after runs.

| case | before (base) | after |
|---|---|---|
| (a) default env, sacrificial `HOME` | `_DEFAULT_DIR = <sac>/.devon/community/group_trips`; DB `probe_g1.db` lands there | `<sac>/.nomorals/community/group_trips`; DB lands there |
| (b) `NM_HOME` isolated, sacrificial `HOME` | `<sac>/.devon/community/group_trips` — **`NM_HOME` ignored**; DB under `<sac>/.devon/…`, nothing under `NM_HOME` | `<NM_HOME>/community/group_trips`; DB lands there, nothing under `<sac>/.devon/` |
| (c) different sacrificial `HOME`, `NM_HOME` unset | `<sac2>/.devon/community/group_trips` | `<sac2>/.nomorals/community/group_trips` |
| (d) post-import move (`HOME` + `NM_HOME` changed after import) | `_DEFAULT_DIR` stays `<sac_d>/.devon/community/group_trips` — **frozen at import**; DB lands in the old home | `_DEFAULT_DIR` follows to `<nm_bB>/community/group_trips`; DB lands there |
| (e) unset default, value check | — | `_DEFAULT_DIR = <sac>/.nomorals/community/group_trips`, `str` type, absent from module `__dict__` (still lazy) |

(Case (d) after lists a second DB file under the pre-move
`NM_HOME` — that is case (b)'s file; the case-(d) store landed
only in the post-move home.)

## What changed

| File | Change |
|---|---|
| `nomorals/travel/groups.py` | Lazy `_default_dir()` via `nm_path("community", "group_trips")` + PEP 562 `__getattr__` for `_DEFAULT_DIR` (slice-160/166 shape: reassignment still wins via `globals().get`, `mock.patch` is the safe patch mechanism); `GroupTripStore.__init__` resolves via `_default_dir()`; explicit `db_path` still wins. The three docstrings that stated the default location now say `~/.nomorals/community/group_trips/` (`$NM_HOME` when set) — they would otherwise lie about the new default. (+30 / −4 lines) |
| `tests/test_group_travel.py` | `test_chat_full_flow`'s `g._DEFAULT_DIR = tmp_path` (the freeze-trap site slice 166 warned about — a plain assignment with no restore) converted to `mock.patch.object` the slice-162 way (`from unittest import mock` at module level; the in-function import tripped a new I001, fixed by moving it up). New pin test `test_default_dir_honours_nm_home` (see below). |
| `tests/test_lazy_constants_guard.py` | Pin updated as the task requires: `LAZY_CONSTANTS` gains `"nomorals/travel/groups.py": frozenset({"_DEFAULT_DIR"})` (19 → 20 names, 15 → 16 modules), `EXPECTED_PATH` gains `("nomorals/travel/groups.py", "_DEFAULT_DIR"): ("community", "group_trips")`, and the two "15 modules" docstring mentions → 16. No guard logic touched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,253 → **53,254** (+1 pin test), total lines 2,261,295 → **2,261,368** (+73 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,759 → **1,471,787** (+28 counted); date/branch → 2026-12-19 `feat/games-classes-improve-slice179`. |
| `docs/CAPS_SWEEP_SLICE179.md` | This doc. |

No `.py` file was added or removed between regen and commit.
`wa_provisioner.py` untouched; no other `.devon`-home site
converted — this slice is only the groups default.

### The pin test

`tests/test_group_travel.py::test_default_dir_honours_nm_home`
sets `NM_HOME`/`HOME` *after* import and pins: default equals
`nm_path("community", "group_trips")` under the isolated home;
`_DEFAULT_DIR` absent from `__dict__`; a bare
`GroupTripStore("test:probe")` creates its DB under the
isolated home and nothing under the fake home; an explicit
`db_path` still wins; a post-import `NM_HOME` move is followed
(second home, second DB); with `NM_HOME` unset the default is
`<fakehome>/.nomorals/community/group_trips` — never the legacy
`.devon` home. **Proven to fail on pristine base**: the new
test file copied into a base worktree (`3c934daa`,
`pin_on_base.txt`) fails at the first assertion —
`PosixPath('<base_home>/.devon/community/group_trips') !=
'<tmp>/nmhome/community/group_trips'` — and passes after
(`pin_after.txt`, exit 0).

## Before / after

### Travel groups tests (4 files)

`test_group_travel.py`, `test_travel_groups_failures.py`,
`test_travel_sweep.py`, `test_gapfix_travel_visa.py`.

| | before (pristine base) | after |
|---|---|---|
| collected | 108 | **109** (+1 pin test) |
| passed / failed / skipped | **108 / 0 / 0** (`groups_before.xml`) | **109 / 0 / 0** (`groups_after.xml`) |

### Seam lane — groups subsets

`TestTravelCommunity` (`test_remaining_tier3.py`),
`TestTravelGroupsPort` + `TestTravelGroupsNamespace`
(`test_mongo_p5.py`).

| | before | after |
|---|---|---|
| collected | 23 | 23 |
| passed / failed / skipped | **2 / 0 / 21** (`seam_before.xml`) | **2 / 0 / 21** (`seam_after.xml`) |

The 21 skips are the mongo-rung tests (no live store) on both
sides; failure sets identical (empty).

### Slice-169 guard test

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** (`guardtest_before.xml`) | **4 / 0** (`guardtest_after.xml`) |

The guard's fresh-interpreter leg now covers the new constant
too: it reads `_DEFAULT_DIR` under `NM_HOME=A`, switches to
`B`, and proves `mock.patch.object` leaves laziness intact —
all green with the updated pin.

### Dynamic imports (sanity, not in the required set)

`tests/test_slice141_dynamic_imports.py`: **2/2 passed**
after (`dynimports_after.xml`). (First attempt used the wrong
filename `test_dynamic_imports_are_frozen.py` — no such file,
pytest exit 4; re-run with the correct name. That exit 4 was
my invocation error, not a test failure.)

### Neighbours — standard 9-file set (249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`) | **248 / 0 / 1** (`neighbours_after.xml`) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | `test_9_boomplay_search_live` (same test, same live-search cause: http_403) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): base counts
taken on the worktree files at base (same content as the
`git show 3c934daa:` blobs — the scratch-copy ruff run was
discarded, it picked up a different rule set outside the repo
tree), vs the worktree files after the edit, same invocation
from inside the worktree.

| | base | after |
|---|---|---|
| `nomorals/travel/groups.py` | 5 findings: 3 × B905, 1 × SIM105, 1 × F401 | 5 findings: identical codes and counts, line-shifted +30 (the new lazy helper sits above them) |
| `tests/test_group_travel.py` | 2 findings: 1 × F401, 1 × F841 | 2 findings: identical codes, F841 line-shifted +1 (the added import line). An intermediate run showed a new I001 from an in-function `from unittest import mock`; fixed by moving the import to module level, re-run clean. |
| `tests/test_lazy_constants_guard.py` | 0 findings | 0 findings |

All findings are pre-existing; nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,253 → **53,254** (+1 pin test), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,295 → **2,261,368** (+73 counted),
`nomorals/` lines 1,471,759 → **1,471,787** (+28 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice179`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,253`, `2,261,295`, `1,471,759`,
`slice178` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s179/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 07:49:17 → 07:54:23 UTC (306 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 69.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–178. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s179/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout. Two
adjacent traps were caught and discarded: the first baseline
driver failed outright because `~` expanded under the exported
sacrificial `HOME` (rewritten with absolute paths, re-run
clean), and the first ruff-base run on scratch copies outside
the repo tree picked up a different rule set (re-done on the
worktree files under the repo config).

## Leftovers

- The old `~/.devon/community/group_trips/` data is **not
  migrated**: existing group-trip DBs stay where they are and
  remain readable via an explicit `db_path`, but a bare store
  no longer looks there. Whether a legacy read/migration (the
  slice-57 seasons shape) is wanted is a follow-up decision,
  not this slice's fix.
- Same frozen-`.devon`-default shape remains in other organs
  (out of scope — this slice is only the groups default):
  `nomorals/community/miniapps.py:59` `_DEFAULT_DIR`
  (`~/.devon/community/miniapps`), `social/wa_provisioner.py:232`
  (WhatsApp sessions — a genuinely different home), and the
  other 39 `Path.home() / ".devon"` sites tree-wide. Each is
  its own decision; the `miniapps` one is the closest sibling
  (same `community/` namespace shape).
- `test_chat_never_raises` / `test_chat_usage` still drive the
  bare `/gtrip` default with no patch: under an ambient
  (unset-`NM_HOME`) pytest run they now create
  `~/.nomorals/community/group_trips/test_g1.db` instead of the
  old `~/.devon/…` file — the same class of behaviour as every
  other bare-default test since slice 166, and isolated in this
  slice's runs by the ambient `NM_HOME`. (At base they were
  accidentally isolated by `test_chat_full_flow`'s leaked
  reassignment; that leak is gone now that the site uses
  `mock.patch`.)
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–178's leftovers too).
- Ruff on the touched files still carries the pre-existing
  findings (groups.py: 3 × B905, 1 × SIM105, 1 × F401;
  test_group_travel.py: 1 × F401, 1 × F841) — untouched, out of
  scope.
