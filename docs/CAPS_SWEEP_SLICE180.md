# Caps sweep — slice 180: the mini-apps default leaves the legacy `.devon` home

## What this slice did

The slice-179 leftover, closest sibling, same shape:
`nomorals/community/miniapps.py:59` `_DEFAULT_DIR` was
`Path.home() / ".devon" / "community" / "miniapps"`, evaluated
once at import time — the `.devon` home, not `.nomorals`,
frozen regardless of `NM_HOME`. This slice settles the question
with evidence and fixes it at the cause in the exact
slice-160/166/179 shape: the default is now a lazy
`_default_dir()` resolved through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`) at
construction/call time, served as a PEP 562 `__getattr__`
`_DEFAULT_DIR`, so a bare `MiniAppStore()` — and the `/miniapp`
chat drive plus the registry/parties callers, which construct
it bare — lands under `$NM_HOME/community/miniapps`
(default `~/.nomorals/community/miniapps`). Classification
**(c)**: the data belongs under `NM_HOME`/`.nomorals` like the
rest of the community family. One new pin test; the slice-169
lazy-constant guard pin updated (20 → 21 names, 16 → 17
modules) in the same commit.

Worktree `~/workspace/nomorals-2.0-gc-s180`, base `94c0c3fa`
(slice 179 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s180/tmp`. All probes and
pytest runs used a sacrificial `HOME` plus an isolated
`NM_HOME`; the real `~/.devon` and `~/.nomorals` were
snapshotted before/after every probe and run and are untouched
throughout (`diff homes_before.txt
homes_after_before_runs.txt`: identical, 8,682 files; same
after the after-probe).

## Diagnosis — the home map, and why (c)

### 1. What `_DEFAULT_DIR` stores, and its only read

`_DEFAULT_DIR` is the mini-apps state dir: one JSON file per
group chat (`<sanitized group key>.json`) holding that group's
polls, quizzes, shared expenses and RSVPs — community group
state, "group-scoped JSON … keyed by platform + chat id"
(module docstring). Its only production read is
`MiniAppStore.__init__` (base line 111):
`self.data_dir = Path(data_dir) if data_dir else _DEFAULT_DIR`.
The `__init__` reads the module global at *call* time, so
reassigning the module attribute would work — but the `Path`
itself is built at *import* time (`Path.home()` evaluated
once), so a post-import `HOME`/`NM_HOME` move is never
followed. Callers: `control_miniapp` (base, `control_miniapp`
body) passes an explicit `data_dir` only when
`context.settings.community_dir` is set (then
`<community_dir>/miniapps/`); otherwise it constructs a bare
`MiniAppStore()`. The same bare construction happens in
`nomorals/community/registry.py:40` and
`nomorals/community/parties.py:1734` when no dir is supplied.
Every test in the tree passes an explicit `data_dir` — no test
pinned the `.devon` path and no test used a freeze-trap
assignment on this constant, so no existing test needed
re-pinning.

### 2. The `.devon` home is legacy, not a live home family

- There is **no `DEVON_HOME` env var and no `devon_home`
  resolver anywhere in the tree** (slice 179's finding, still
  true at this base). `.devon` is not a resolvable home family;
  it is a hardcoded legacy path.
- `Settings.home` defaults to `~/.nomorals`
  (`nomorals/core/config.py:1820`); `nm_home()` /
  `nm_path()` is the canonical seam (`NM_HOME` wins, default
  `~/.nomorals`).
- The community-family precedent is direct and now double:
  slice 57 moved seasons — the same kind of data (community
  group state, same `community/` namespace) — out of
  `~/.devon/community/seasons` into `$NM_HOME/community/seasons`,
  and slice 179 moved group trips — group polls, votes,
  expenses, RSVPs, the same state family as mini-apps —
  out of `~/.devon/community/group_trips` into
  `$NM_HOME/community/group_trips`. Mini-apps are polls,
  expenses and RSVPs for a group chat: the same data, the same
  namespace, the same decision.
- The slice-165 precedent (`wa_provisioner.py:232`) does not
  save `.devon` here: that path is WhatsApp *session* state,
  a genuinely different home. Mini-apps are community group
  state, not session state, and nothing in the tree says they
  belong with the sessions.
- History: `git log -S '_DEFAULT_DIR' --
  nomorals/community/miniapps.py` shows the constant entered
  this branch history in squash commit `e6a9545e`
  ("Arbitration rule (3)") with `.devon` baked in — the same
  commit that introduced the group-trips constant — predating
  the NM_HOME migration (slice 57) and the home seam (slices
  160–166). No commit ever decided mini-apps should *stay* on
  `.devon`; slices 165/166/179 merely deferred it as out of
  seam scope.

So: (a) is out — `.devon` is not the intended home, it is the
legacy one; (b) is out — the probe below shows the default is
frozen, not dynamic; **(c)** is the evidence: the data is
community group state of the same family as seasons and group
trips, and the rest of the community family already honours
`NM_HOME`. A bare `MiniAppStore()` in an isolated-`NM_HOME`
drive wrote into `<sac>/.devon` — the exact leak slice 166
fixed for the other travel defaults and slice 179 fixed for
group trips.

### 3. Probe evidence (base vs after)

Probe `~/workspace/cap-sweep-scratch/s180/probe/probe_before.py`,
fresh subprocess per case (fresh import each time), worktree
guard asserted on every run.

| case | before (base) | after |
|---|---|---|
| (a) default env, sacrificial `HOME` | `_DEFAULT_DIR = <sac>/.devon/community/miniapps` (a `Path`, in `__dict__`); app JSON `telegram_999.json` lands there | `<sac>/.nomorals/community/miniapps` (a `str`, absent from `__dict__`); JSON lands there |
| (b) `NM_HOME` isolated, sacrificial `HOME` | `<sac>/.devon/community/miniapps` — **`NM_HOME` ignored**; JSON under `<sac>/.devon/…`, nothing under `NM_HOME` | `<NM_HOME>/community/miniapps`; JSON lands there, nothing under `<sac>/.devon/` |
| (c) different sacrificial `HOME`, `NM_HOME` unset | `<sac2>/.devon/community/miniapps` | `<sac2>/.nomorals/community/miniapps` |
| (d) post-import move (`HOME` + `NM_HOME` changed after import) | `_DEFAULT_DIR` stays `<sac_d>/.devon/community/miniapps` — **frozen at import**; JSON lands in the old home | `_DEFAULT_DIR` follows to `<nm_bB>/community/miniapps`; JSON lands there |
| (e) unset default, value check | — | `_DEFAULT_DIR = <sac>/.nomorals/community/miniapps`, `str` type, absent from module `__dict__` (still lazy); `MiniAppStore().data_dir` stays a `Path` |

## What changed

| File | Change |
|---|---|
| `nomorals/community/miniapps.py` | Lazy `_default_dir()` via `nm_path("community", "miniapps")` + PEP 562 `__getattr__` for `_DEFAULT_DIR` (slice-160/166/179 shape: reassignment still wins via `globals().get`, `mock.patch` is the safe patch mechanism); `MiniAppStore.__init__` resolves via `Path(_default_dir())` — the lazy value is a `str`, and `data_dir` must stay a `Path` for `_path()`'s `/` join, so the bare branch wraps it in `Path(...)` rather than assigning `_DEFAULT_DIR` directly. Explicit `data_dir` still wins. The module docstring that stated the default location now says `~/.nomorals/community/miniapps/` (`$NM_HOME` when set) — it would otherwise lie about the new default. (+42 / −3 lines) |
| `tests/test_community_miniapps.py` | New pin test `test_default_dir_honours_nm_home` (see below). No existing test touched: none pinned the frozen default and none used a freeze-trap patch on this constant. |
| `tests/test_lazy_constants_guard.py` | Pin updated as the task requires: `LAZY_CONSTANTS` gains `"nomorals/community/miniapps.py": frozenset({"_DEFAULT_DIR"})` (20 → 21 names, 16 → 17 modules), `EXPECTED_PATH` gains `("nomorals/community/miniapps.py", "_DEFAULT_DIR"): ("community", "miniapps")`, and the three "16 modules" docstring mentions → 17. No guard logic touched. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,254 → **53,255** (+1 pin test), total lines 2,261,368 → **2,261,444** (+76 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,787 → **1,471,818** (+31 counted); date/branch → 2026-12-19 `feat/games-classes-improve-slice180`. |
| `docs/CAPS_SWEEP_SLICE180.md` | This doc. |

No `.py` file was added or removed between regen and commit.
`wa_provisioner.py` untouched; no other `.devon`-home site
converted — this slice is only the miniapps default.
`_PANEL_DIR` (`nomorals/community/miniapps.py:1060`, panels)
is a separate frozen constant in the same file and is
deliberately untouched — it is its own decision (see
Leftovers).

### The pin test

`tests/test_community_miniapps.py::test_default_dir_honours_nm_home`
sets `NM_HOME`/`HOME` *after* import and pins: default equals
`nm_path("community", "miniapps")` under the isolated home;
`_DEFAULT_DIR` absent from `__dict__`; a bare
`MiniAppStore()` has a `Path` `data_dir` and its `put()` lands
`telegram_123.json` under the isolated home and nothing under
the fake home; an explicit `data_dir` still wins; a post-import
`NM_HOME` move is followed (second home, second JSON); with
`NM_HOME` unset the default is
`<fakehome>/.nomorals/community/miniapps` — never the legacy
`.devon` home. **Proven to fail on pristine base**: the new
test file copied into a base worktree (`94c0c3fa`,
`pin_on_base.txt`) fails at the first assertion —
`PosixPath('<fakehome>/.devon/community/miniapps') !=
'<tmp>/nmhome/community/miniapps'` — and passes after
(exit 0).

## Before / after

### Community miniapps tests (3 files)

`test_community_miniapps.py`,
`test_community_miniapps_failures.py`, `test_panels.py`.

| | before (pristine base) | after |
|---|---|---|
| collected | 59 | **60** (+1 pin test) |
| passed / failed / skipped | **59 / 0 / 0** (`miniapps_before.xml`) | **60 / 0 / 0** (`miniapps_after.xml`) |

### Slice-169 guard test

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** (`guard_before.xml`) | **4 / 0** (`guard_after.xml`) |

The guard's fresh-interpreter leg now covers the new constant
too: it reads `_DEFAULT_DIR` under `NM_HOME=A`, switches to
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
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | `test_9_boomplay_search_live` (same test, same cause) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.
(The before run was interrupted once by a runtime restart
with no output file — the log was gone, the worktree was
verified clean, and the run was re-done from scratch; the
numbers above are from the completed re-run, 285 s.)

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): base counts
taken via `git show 94c0c3fa:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit, same
invocation from inside the worktree.

| | base | after |
|---|---|---|
| `nomorals/community/miniapps.py` | 5 findings: 3 × UP037, 2 × B905 | 5 findings: identical codes and counts, line-shifted +34 (the new lazy helper sits above them) |
| `tests/test_community_miniapps.py` | 1 finding: 1 × F401 (`json` imported but unused) | 1 finding: identical code |
| `tests/test_lazy_constants_guard.py` | 0 findings | 0 findings |

All findings are pre-existing; nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,254 → **53,255** (+1 pin test), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,368 → **2,261,444** (+76 counted),
`nomorals/` lines 1,471,787 → **1,471,818** (+31 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice180`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,254`, `2,261,368`, `1,471,787`,
`slice179` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s180/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 08:12:03 → 08:16:03 UTC (240 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 69.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–179. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s180/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout. One
adjacent trap was caught and discarded: the first neighbours
before-run was interrupted by a runtime restart with no output
file and its exec log gone — the worktree was verified clean
(`git status` empty, HEAD still `94c0c3fa`) and the run was
re-done from scratch rather than trusting any partial state.

## Leftovers

- The old `~/.devon/community/miniapps/` data is **not
  migrated**: existing mini-app JSON files stay where they are
  and remain readable via an explicit `data_dir`, but a bare
  store no longer looks there. Whether a legacy read/migration
  (the slice-57 seasons shape) is wanted is a follow-up decision,
  not this slice's fix.
- Same frozen-`.devon`-default shape remains in other organs
  (out of scope — this slice is only the miniapps default):
  `nomorals/community/miniapps.py:1060` `_PANEL_DIR`
  (`~/.devon/community/panels` — owner-scoped panels, a
  different constant in the same file, its own decision),
  `social/wa_provisioner.py:232` (WhatsApp sessions — a
  genuinely different home), and the other 39
  `Path.home() / ".devon"` sites tree-wide. Each is its own
  decision.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–179's leftovers too).
- Ruff on the touched files still carries the pre-existing
  findings (miniapps.py: 3 × UP037, 2 × B905;
  test_community_miniapps.py: 1 × F401) — untouched, out of
  scope.