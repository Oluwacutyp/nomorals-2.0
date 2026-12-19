# Caps sweep — slice 181: the panels default leaves the legacy `.devon` home

## What this slice did

The slice-180 leftover, same file, different constant:
`nomorals/community/miniapps.py:1096` `_PANEL_DIR` was
`Path.home() / ".devon" / "community" / "panels"`, evaluated
once at import time — the `.devon` home, not `.nomorals`,
frozen regardless of `NM_HOME`. This slice settles the question
with evidence and fixes it at the cause in the exact
slice-160/166/179/180 shape: the default is now a lazy
`_panel_dir()` resolved through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`) at
construction/call time, served as a PEP 562 `__getattr__`
`_PANEL_DIR`, so a bare `PanelStore()` — and the `/panel` chat
drive plus the `create_panel`/`digest`/`due_refreshes`/
`refresh_panel` helpers, which construct it bare — lands under
`$NM_HOME/community/panels` (default
`~/.nomorals/community/panels`). Classification **(c)**: the
data belongs under `NM_HOME`/`.nomorals` like the rest of the
community family — owner scoping is by file inside the one dir,
not by directory, so nothing about the home move changes it.
One new pin test; the slice-169 lazy-constant guard pin updated
(21 → 22 names, 17 modules unchanged) in the same commit.

Worktree `~/workspace/nomorals-2.0-gc-s181`, base `64ec7ba9`
(slice 180 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s181/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated
`NM_HOME`; the real `~/.devon` and `~/.nomorals` were
snapshotted before/after every probe and run and are untouched
throughout (`diff homes_before.txt homes_after_doctor.txt`:
identical, 8,682 files) — with one pre-existing exception
found and cleaned mid-slice, see "A leak found in the
before-run" below.

## Diagnosis — the home map, and why (c)

### 1. What `_PANEL_DIR` stores, and its only read

`_PANEL_DIR` is the panels state dir. A Panel is a
user-described, persistent, connector-backed mini-app
("track my marathon training" → `Panel(data_source="strava")`)
that refreshes from its connector on a cadence and answers
questions in chat (module comment, "Panels (Hark pattern)").
One JSON file per user key (`<sanitized user_key>.json`) holds
that user's panels — name, data source, description,
query template, cadence, last snapshot + timestamp. Its only
production read is `PanelStore.__init__` (base line 1170):
`self.data_dir = Path(data_dir) if data_dir else _PANEL_DIR`.
The `__init__` reads the module global at *call* time, so
reassigning the module attribute would work — but the `Path`
itself is built at *import* time (`Path.home()` evaluated
once), so a post-import `HOME`/`NM_HOME` move is never
followed. Callers: `create_panel`, `due_refreshes`, `digest`,
`refresh_panel`, `ask_panel` and `control_panel` all construct
a bare `PanelStore()` when no store is supplied; the live chat
path (`nomorals/agents/partner/runtime.py:14806-14807`) calls
`control_panel(...)` with no store, so it always takes the
bare path. `control_panel` has no `settings.community_dir`
override (unlike `control_miniapp`), so there is no explicit-dir
escape hatch on the live path at all. Every test in the tree
passes an explicit `data_dir` — no test pinned the `.devon`
path and no test used a freeze-trap assignment on this
constant, so no existing test needed re-pinning.

### 2. Owner scoping is by file, not by directory — and it is preserved exactly

"Owner-scoped" here does **not** mean an owner home. The owner
id is never part of the path: `PanelStore._path(user_key)`
sanitizes the `user_key` parameter into a filename inside the
one shared dir, and every read site (`load`, `save`, `get`,
`find_by_name`, `put`, `remove`) takes `user_key` as a
parameter. The store itself is multi-user — the test
`test_panel_user_scoped` puts Alice's panel in and proves Bob
loads nothing — while the *chat* gatekeeps panels to the
operator (`runtime.py:14803-14808`: "owner's personal data,
owner-only", `user_id="owner"`). So the home question and the
owner question are orthogonal: moving the shared dir under
`NM_HOME` moves every user's file together and separation is
unchanged. The probe (cases (a)/(b)/(d)) and the pin test both
prove two owners stay separate before and after a home move.

### 3. The `.devon` home is legacy, not a live home family

- There is **no `DEVON_HOME` env var and no `devon_home`
  resolver anywhere in the tree** (slice 179's finding, still
  true at this base). `.devon` is not a resolvable home family;
  it is a hardcoded legacy path.
- `Settings.home` defaults to `~/.nomorals`
  (`nomorals/core/config.py:1820`); `nm_home()` /
  `nm_path()` is the canonical seam (`NM_HOME` wins, default
  `~/.nomorals`).
- The community-family precedent is now triple: slice 57 moved
  seasons — the same kind of data (community state, same
  `community/` namespace) — out of
  `~/.devon/community/seasons` into `$NM_HOME/community/seasons`,
  slice 179 moved group trips — group polls, votes, expenses,
  RSVPs — out of `~/.devon/community/group_trips` into
  `$NM_HOME/community/group_trips`, and slice 180 moved
  mini-apps — polls, quizzes, shared expenses, RSVPs — out of
  `~/.devon/community/miniapps`. Panels are the fourth member
  of that family, in the same file, the same namespace, the
  same persistence shape (JSON files, one per key).
- The slice-165 precedent (`wa_provisioner.py:232`) does not
  save `.devon` here: that path is WhatsApp *session* state,
  a genuinely different home. Panels are community state, not
  session state, and nothing in the tree says they belong with
  the sessions. The runtime comment ("owner's personal data")
  describes *who may read them*, not *where they live* — the
  owner's personal data in this system lives under the data
  home like everything else; no owner-scoped home exists.
- History: `git log -S '_PANEL_DIR' --
  nomorals/community/miniapps.py` shows the constant entered
  this branch history in squash commit `e6a9545e`
  ("Arbitration rule (3)") with `.devon` baked in — the same
  commit that introduced the mini-apps and group-trips
  constants — predating the NM_HOME migration (slice 57) and
  the home seam (slices 160–166). No commit ever decided panels
  should *stay* on `.devon`; slices 165/166/179/180 merely
  deferred it as out of seam scope.

So: (a) is out — `.devon` is not the intended home, it is the
legacy one; (b) is out — the probe below shows the default is
frozen, not dynamic; **(c)** is the evidence: the data is
community state of the same family as seasons, group trips and
mini-apps, and the rest of the community family already honours
`NM_HOME`. A bare `PanelStore()` in an isolated-`NM_HOME`
drive wrote into `<sac>/.devon` — the exact leak slice 166
fixed for the other travel defaults and slices 179/180 fixed
for group trips and mini-apps. The classification was checked
honestly, not carried over: the one way (c) could have failed
— an owner-scoped home — does not exist, because owner scoping
is a filename parameter, not a path.

### 4. Probe evidence (base vs after)

Probe `~/workspace/cap-sweep-scratch/s181/probe/probe_panels.py`,
fresh subprocess per case (fresh import each time), worktree
guard asserted on every run. Each case creates panels for two
owners (`owner` + `alice`) via a bare store and checks Bob
loads nothing.

| case | before (base) | after |
|---|---|---|
| (a) default env, sacrificial `HOME` | `_PANEL_DIR = <sac>/.devon/community/panels` (a `Path`, in `__dict__`); `owner.json` + `alice.json` land there; Bob loads `[]` | `<sac>/.nomorals/community/panels` (a `str`, absent from `__dict__`); JSONs land there; Bob loads `[]` |
| (b) `NM_HOME` isolated, sacrificial `HOME` | `<sac>/.devon/community/panels` — **`NM_HOME` ignored**; JSONs under `<sac>/.devon/…`, nothing under `NM_HOME` | `<NM_HOME>/community/panels`; JSONs land there, nothing under `<sac>/.devon/`; Bob loads `[]` |
| (c) different sacrificial `HOME`, `NM_HOME` unset | `<sac2>/.devon/community/panels` | `<sac2>/.nomorals/community/panels` |
| (d) post-import move (`HOME` + `NM_HOME` changed after import) | `_PANEL_DIR` stays `<sac_d>/.devon/community/panels` — **frozen at import**; JSON lands in the old home | `_PANEL_DIR` follows to `<nm_bB>/community/panels`; JSON lands there |
| (e) unset default, value check | — | `_PANEL_DIR = <sac>/.nomorals/community/panels`, `str` type, absent from module `__dict__` (still lazy); `PanelStore().data_dir` stays a `Path`; explicit `data_dir` wins |

### 5. A leak found in the before-run (pre-existing, not this slice's)

During the base before-run, the test
`tests/test_panels.py:61` (`create_panel(None, None, None,
store=None)`) constructs a bare `PanelStore()` and saves an
"Untitled panel" — at base that write landed in the
*sacrificial* run home, `run_home/.devon/community/panels/owner.json`
(08:17:37 UTC), despite `NM_HOME` being set to an isolated dir
in that shell: the frozen `.devon` default leaking in the
suite's own test run. After the fix the identical test writes
to `run_nmhome/community/panels/owner.json` (08:24:01 UTC).
Separately, a `~/.nomorals/community/group_trips/test_g1.db`
appeared in the *real* home at 08:21:55 UTC, during the base
neighbours before-run — before any edit existed on disk, so it
cannot be this slice's doing; the name matches
`tests/test_travel_groups_failures.py:452` (`chat id="g1"`).
It was moved to `~/workspace/cap-sweep-scratch/s181/leaked/`
for inspection and the real homes re-verified identical to the
pre-slice snapshot; it did not recur in the after-runs. Both
are pre-existing home leaks in the suite, out of this slice's
scope (only `_PANEL_DIR` is in scope), recorded here so the
next slice can chase them.

## What changed

| File | Change |
|---|---|
| `nomorals/community/miniapps.py` | Lazy `_panel_dir()` via `nm_path("community", "panels")` + PEP 562 `__getattr__` branch for `_PANEL_DIR` (slice-160/166/179/180 shape: reassignment still wins via `globals().get`, `mock.patch` is the safe patch mechanism); the import-time `_PANEL_DIR = Path.home() / ".devon" / ...` assignment is gone; `PanelStore.__init__` resolves via `Path(_panel_dir())` — the lazy value is a `str`, and `data_dir` must stay a `Path` for `_path()`'s `/` join, so the bare branch wraps it in `Path(...)` rather than assigning `_PANEL_DIR` directly (the same str-vs-Path adaptation slice 180 needed). Explicit `data_dir` still wins. Owner separation is untouched: `user_key` stays a filename parameter. No docstring stated the panels default location, so none needed updating; the Panels section header now notes where the default lives. (+46 / −5 lines) |
| `tests/test_panels.py` | New pin test `test_panel_dir_honours_nm_home` (see below). No existing test touched: none pinned the frozen default and none used a freeze-trap patch on this constant. |
| `tests/test_lazy_constants_guard.py` | Pin updated as the task requires: `LAZY_CONSTANTS` gains `"_PANEL_DIR"` on the miniapps entry (21 → 22 names, 17 modules unchanged), `EXPECTED_PATH` gains `("nomorals/community/miniapps.py", "_PANEL_DIR"): ("community", "panels")`, and the "21 lazy constants" docstring mention → 22. No guard logic touched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,255 → **53,256** (+1 pin test), total lines 2,261,444 → **2,261,534** (+90 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,818 → **1,471,852** (+34 counted); date/branch → 2026-12-19 `feat/games-classes-improve-slice181`. |
| `docs/CAPS_SWEEP_SLICE181.md` | This doc. |

No `.py` file was added or removed between regen and commit.
`wa_provisioner.py` untouched; no other `.devon`-home site
converted — this slice is only the panels default.
`_DEFAULT_DIR` (slice 180, already done) untouched.

### The pin test

`tests/test_panels.py::test_panel_dir_honours_nm_home`
sets `NM_HOME`/`HOME` *after* import and pins: default equals
`nm_path("community", "panels")` under the isolated home;
`_PANEL_DIR` absent from `__dict__`; a bare
`PanelStore()` has a `Path` `data_dir` and its `create_panel`
calls land `owner.json` + `alice.json` under the isolated home
and nothing under the fake home; the two owners stay separate
(Bob loads `[]`) and an explicit `data_dir` still wins; a
post-import `NM_HOME` move is followed (second home, second
JSONs, owners still separate); with `NM_HOME` unset the default
is `<fakehome>/.nomorals/community/panels` — never the legacy
`.devon` home. **Proven to fail on pristine base**: the new
test file copied into a base extraction (`64ec7ba9`,
`git archive`, `s181/base/`) fails at the first assertion —
`PosixPath('<runhome>/.devon/community/panels') !=
'<tmp>/nmhome/community/panels'` — and passes after
(exit 0).

## Before / after

### Panels / miniapps tests (3 files)

`test_community_miniapps.py`,
`test_community_miniapps_failures.py`, `test_panels.py`.

| | before (pristine base) | after |
|---|---|---|
| collected | 60 | **61** (+1 pin test) |
| passed / failed / skipped | **60 / 0 / 0** (`miniapps_before.xml`) | **61 / 0 / 0** (`miniapps_after.xml`) |

### Slice-169 guard test

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** (`guard_before.xml`) | **4 / 0** (`guard_after.xml`) |

The guard's fresh-interpreter leg now covers the new constant
too: it reads `_PANEL_DIR` under `NM_HOME=A`, switches to
`B`, and proves `mock.patch.object` leaves laziness intact —
all green with the updated pin.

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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: `site_error`) | `test_9_boomplay_search_live` (same test, same cause: `http_403`) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.
(The skip reason text differs between the two runs —
`site_error` vs `http_403` — but it is the same test failing
to reach the live Boomplay search, not a behaviour change.)

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): base counts
taken via `git show 64ec7ba9:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit, same
invocation from inside the worktree.

| | base | after |
|---|---|---|
| `nomorals/community/miniapps.py` | 5 findings: 3 × UP037, 2 × B905 | 5 findings: identical codes and counts, line-shifted +38 (the new lazy helper sits above them) |
| `tests/test_panels.py` | 0 findings | 0 findings |
| `tests/test_lazy_constants_guard.py` | 0 findings | 0 findings |

All findings are pre-existing; nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,255 → **53,256** (+1 pin test), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,444 → **2,261,534** (+90 counted),
`nomorals/` lines 1,471,818 → **1,471,852** (+34 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice181`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,255`, `2,261,444`, `1,471,818`,
`slice180` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s181/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 08:28:46 → 08:33:07 UTC (261 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 68.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–180. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s181/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout. One
adjacent trap was caught and discarded: the first after-run
homes diff looked like thousands of real-home files had
vanished — the `find ~/.devon ~/.nomorals` in that shell had
expanded `~` against the exported sacrificial `HOME`, so it
listed the run home instead of the real home; re-running with
absolute paths showed the real homes identical.

## Leftovers

- The old `~/.devon/community/panels/` data is **not
  migrated**: existing panel JSON files stay where they are
  and remain readable via an explicit `data_dir`, but a bare
  store no longer looks there. Whether a legacy read/migration
  (the slice-57 seasons shape) is wanted is a follow-up decision,
  not this slice's fix.
- Same frozen-`.devon`-default shape remains in other organs
  (out of scope — this slice is only the panels default):
  `social/wa_provisioner.py:232` (WhatsApp sessions — a
  genuinely different home), and the other 39
  `Path.home() / ".devon"` sites tree-wide. Each is its own
  decision. With this slice, `nomorals/community/miniapps.py`
  has no frozen `.devon` constant left.
- The two home leaks found during this slice's runs are
  pre-existing and out of scope (see §5 above): the base-run
  `test_g1.db` written into the real
  `~/.nomorals/community/group_trips/` during the neighbours
  before-run, and the bare-store write the suite itself makes
  (now correctly under `NM_HOME`, but only because this slice
  moved the default). Which neighbour test writes `test_g1.db`
  without honouring `NM_HOME` is unidentified — worth a
  focused look, since a test writing into the real home is a
  live leak, not a hypothetical one.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–180's leftovers too).
- Ruff on the touched files still carries the pre-existing
  findings (miniapps.py: 3 × UP037, 2 × B905) — untouched, out of
  scope.
