# Caps sweep — slice 182: the slice-181 leftover — which test writes `test_g1.db` into the real home

## What this slice did

The slice-181 leftover (2), settled with evidence: two tests in
`tests/test_group_travel.py` — `test_chat_never_raises` (line 304)
and `test_chat_usage` (line 314) — drive the bare `/gtrip` chat
surface with no context, so each constructs a bare
`GroupTripStore("test:g1")` whose construction creates
`~/.nomorals/community/group_trips/test_g1.db` in the **real home**
(77,824 bytes, 9 tables, 0 rows — byte-identical, md5
`4f767ec6cde8631cde8ef28c4765dbc1`, to the DB slice 181 found).
Both are now isolated test-side in the slice-175 shape
(`(monkeypatch, tmp_path)` + `NM_HOME` set to `tmp_path/"nmhome"`);
every assertion is unchanged, and a new guard test pins the
real home untouched. Classification: **test-side isolation work
(slices 151/152/154/175 pattern), NOT a production defect** —
production resolves the bare default correctly through the lazy
`nm_path` seam (slice 179), proven by the isolated-`NM_HOME`
probe below. No production code touched.

Worktree `~/workspace/nomorals-2.0-gc-s182`, base `748238d7`
(slice 181 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s182/tmp`. The real
`~/.nomorals` was snapshotted (whole tree, 8,154 files) before
every plain run; every `test_g1.db` a run created in the real
home was moved aside to
`~/workspace/cap-sweep-scratch/s182/leaked/` (never deleted) —
four copies, all md5-identical to slice 181's leaked DB.

## Diagnosis — the bisection trail

### 1. The standard 9-file neighbour set does NOT reproduce it

The 9-file set from slice 181 (`test_layering.py`,
`test_fix17_weaknesses.py`, `test_slots_quickstart.py`,
`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_wager_integrity.py`, `test_world_prosperity.py`) was run
plain first, on pristine base, no `NM_HOME`, 08:35:41–08:39:49
UTC (248 s): **249 tests, 248 passed, 0 failed, 1 skipped**
(`test_9_boomplay_search_live`, live Boomplay search
unavailable: `site_error`). The real home after the run:
`~/.nomorals/community/group_trips/` **still empty — no
`test_g1.db`**. None of the 9 files mentions `control_gtrip`,
`GroupTripStore`, or `group_trips` (grep, exit 1), so the set
cannot be the writer. That also means slice 181's 08:21:55
appearance — inside its own neighbours-run window, per the
`.xml` mtimes — is **not explained by those 9 files**; the most
plausible cause is a concurrent process (another slice agent's
run) creating it while slice 181's neighbours run was in
flight. That provenance stays unproven; what is proven here is
the writer itself, by bisection below.

The 9-file before-run did rewrite five other real-home files
(leftover, not this slice's fix — see "Leftovers"):
`community/panels/owner.json` created (264 B, 08:39:44),
`failures/agency.json` 5,405 → 5,563 B,
`failures/media-download-failures.json` 52,628 → 52,935 B,
`failures/tools.registry.json` 52,740 → 52,888 B,
`planning/world_graph.db` 868,352 → 876,544 B.

### 2. Bisection: one test at a time, plain, snapshot before/after each

The strong lead was slice 179's note: `test_chat_never_raises`
/ `test_chat_usage` in `tests/test_group_travel.py` still drive
the bare group-trips default unpatched. Each suspect was run
alone, plain (no `NM_HOME`), with the whole `~/.nomorals/` tree
snapshotted before and after:

| test (`tests/test_group_travel.py`) | real-home write? |
|---|---|
| `test_chat_never_raises` (line 304) | **YES** — `test_g1.db` created, 77,824 B, 9 tables, 0 rows |
| `test_chat_usage` (line 314) | **YES** — `test_g1.db` created, 77,824 B, 9 tables, 0 rows |
| `test_chat_refuses_dm` (line 272) | no — DM refused before any store is built |
| `test_chat_full_flow` (line 277) | no — slice-179 `mock.patch.object` re-pin holds |
| `test_default_dir_honours_nm_home` (line 319) | no — sets its own `NM_HOME` |

Whole file plain at base: **27 tests, 0 failures**, and the
only real-home change is the `test_g1.db` creation
(`file_plain.xml`, 08:41). So the file has exactly two writers,
and no other test in it writes anywhere into the real home.

### 3. Why it writes: the bare-default path, with evidence

Both writers call `control_gtrip(tail, chat=_group_chat(),
sender="Ada")` with **no `context` argument**. In
`nomorals/travel/groups.py:1386-1404`, `control_gtrip` reads
`settings.community_dir` off the context; with no context there
is none, so `db_path = ""`, and `GroupTripStore("test:g1")`
(`__init__`, line 358-361) falls back to the lazy default
`_default_dir()` → `nm_path("community", "group_trips")` →
`~/.nomorals/community/group_trips/test_g1.db` (group key
`test:g1` sanitizes to `test_g1`). Store construction creates
the directory, the DB file, and the schema (via `sidecar_port`)
even when no row is ever written — hence 77,824 bytes with all
nine tables (`group_trips`, `polls`, `votes`, `expenses`,
`payments`, `budgets`, `legs`, `proposals`, `rsvps`) at 0 rows,
in every copy. The `/gtrip` drive **does** have a
`settings.community_dir` override (unlike `control_panel`, per
slice 181) — the sibling file
`tests/test_travel_groups_failures.py` uses it
(`_gtrip_env(tmp_path)`, line 447) — but these two tests pass
no context at all, so the override is never engaged. The gap is
test-side: no context, no `NM_HOME`.

Proven, not assumed: running both writers with an isolated
`NM_HOME` (`iso_probe.xml`, 2 passed) lands the DB under
`<NM_HOME>/community/group_trips/test_g1.db` (same 9 tables,
0 rows) and leaves the real home untouched. Production resolves
the default correctly; only the tests need isolating.

## What changed

| File | Change |
|---|---|
| `tests/test_group_travel.py` | `test_chat_never_raises` and `test_chat_usage` gain `(monkeypatch, tmp_path)` + `monkeypatch.setenv("NM_HOME", str(tmp_path / "nmhome"))` (slice-175 shape). Assertions byte-identical. New guard test `test_chat_default_path_never_touches_real_home` (slice-175 shape): runs the two writers in a subprocess with `NM_HOME` unset and asserts the real-home `test_g1.db` is byte-identical (or still absent) afterwards, mtime included. Imports added for the guard only: `os`, `subprocess`, `sys`, `xml.etree.ElementTree as ET` (the file already imported `tempfile`, which the guard now uses — this resolves the pre-existing ruff F401, see below). (+54 / −2 lines) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,256 → **53,257** (+1 guard test), total lines 2,261,534 → **2,261,574** (+40 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,852 (unchanged); date/branch → 2026-12-19 `feat/games-classes-improve-slice182`. |
| `docs/CAPS_SWEEP_SLICE182.md` | This doc. |

No production file touched. `test_chat_full_flow`'s
`mock.patch.object` re-pin (slice 179) untouched, as are the
`_DEFAULT_DIR` lazy constant, the clock ratchet pin, the
layering file, `test_dynamic_imports_are_frozen`, the census
(other than the documented regen), the slice-169 guard test,
slices 170–181 fixes, and `wa_provisioner.py`. No `.py` file
was added or removed between regen and commit.

## Before / after

### The writing tests, alone, plain (no `NM_HOME`)

| | before (pristine base) | after |
|---|---|---|
| `test_chat_never_raises` | exit 0, **creates real-home `test_g1.db`, 77,824 B, 0 rows** (`never_raises`) | exit 0, real home byte-identical, `group_trips/` empty (`never_raises_after`) |
| `test_chat_usage` | exit 0, **creates real-home `test_g1.db`, 77,824 B, 0 rows** (`usage`) | exit 0, real home byte-identical, `group_trips/` empty (`usage_after`) |

### The guard test

| | before (pristine base) | after |
|---|---|---|
| `test_chat_default_path_never_touches_real_home` | **FAILS** — proven on a base extraction (`git archive 748238d7`, `s182/base/`), guard appended to the base test file with the writers still unfixed: the subprocess run created the real-home `test_g1.db` (77,824 B), `assert after == before` fails at `test_group_travel.py:406` (`base_guard.xml`, 1 failed) | passes, real home byte-identical (`guard_after`) |

### The file — `tests/test_group_travel.py`

| | before (pristine base) | after |
|---|---|---|
| plain (no `NM_HOME`) | 27 collected, **27 / 0 / 0**; only real-home change: `test_g1.db` created (`file_plain.xml`) | **28 / 0 / 0** (+1 guard); real home byte-identical, `group_trips/` empty (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | — not run at base | **28 / 0 / 0** (`file_iso_after.xml`); nothing lands under the ambient `NM_HOME` — the per-test `NM_HOME` wins over it, as designed |

### Neighbours — standard 9-file set (249 tests)

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neighbours_before.xml`); `group_trips/` empty; 5 other real-home files rewritten (see §1) | **248 / 0 / 1** (`neighbours_after.xml`, 08:43:30–08:46:54 UTC, 204 s); `group_trips/` empty — the plain run leaves the real home's group-trips dir untouched after this fix |
| isolated (`NM_HOME` set) | — not run at base | **248 / 0 / 1** (`neighbours_iso_after.xml`, 08:52:40–08:55:48 UTC, 188 s); only real-home change: `planning/world_graph.db` rewritten (884,736 → 892,928 B) — see Leftovers |
| skip (all three runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable: `site_error` before/plain-after, `http_403` isolated-after) | same test, same cause |

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson): base counts
taken via `git show 748238d7:tests/test_group_travel.py`
piped to ruff with `--stdin-filename`, vs the worktree file
after the edit, same invocation from inside the worktree.

| | base | after |
|---|---|---|
| `tests/test_group_travel.py` | 2 findings: F401 `tempfile` imported but unused, F841 `t1` assigned but never used (`test_group_isolation`) | 1 finding: F841 `t1`, pre-existing, line-shifted +4 |

The F401 is resolved as a side effect of the fix itself —
the guard test uses the already-imported `tempfile`. The F841
is pre-existing and untouched, out of scope.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,256 → **53,257** (+1 guard test), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,261,534 → **2,261,574** (+40 counted),
`nomorals/` lines 1,471,852 (unchanged). Pasted into
`README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice182`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (run together with the slice-169 guard test,
4/4 — 11/11 in `stale_guard_after.xml`). No stale figure remains
in either doc (grep for `53,256`, `2,261,534`, `slice181`
returns nothing). No `.py` file was added or removed between
regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s182/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 08:47:22 → 08:51:30 UTC (248 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–181. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s182/doctor.log`.

## Leftovers

- **Slice 181's 08:21:55 provenance stays unexplained.** The
  writer is proven, but the standard 9-file set does not
  reproduce the leak, and none of those files touches group
  trips — so slice 181's appearance during its neighbours
  window most plausibly came from a concurrent process, not
  from the set. Flagged, not proven.
- **Other real-home writes, found but not fixed (out of scope
  — this slice is only the `test_g1.db` writer):**
  - `~/.nomorals/planning/world_graph.db` is rewritten by the
    neighbour runs **even with `NM_HOME` isolated** (plain
    before/after and isolated-after all rewrite it; isolated
    run: 884,736 → 892,928 B, mtime inside the run window).
    Mechanism proven: `nomorals/planning/graph.py:97-98`
    `_default_db_path()` builds it from
    `os.path.expanduser("~")` — the real home, ignoring
    `NM_HOME` entirely. A later slice's fix (seam or test
    isolation), not this one.
  - `~/.nomorals/community/panels/owner.json` (created 264 B
    in the before-run, rewritten to 526 B at 08:40:35 — a
    timestamp that falls **outside every run of this slice**,
    so a concurrent process is active in this cell) and the
    three failure journals (`failures/agency.json`,
    `failures/media-download-failures.json`,
    `failures/tools.registry.json`) are rewritten across the
    neighbour runs. None of the 9 files touches `PanelStore`
    / `control_panel` (the "panel" hits in
    `test_layering.py` / `test_slots_quickstart.py` /
    `test_wager_integrity.py` are casino/game panels), so the
    panels write is **not** attributable to the 9-file set by
    code inspection; the journals' mtimes fall inside the run
    windows (consistent with the agency/world tests writing
    them) but exact per-file attribution is not proven while
    concurrent activity exists. All five are leftovers for a
    later slice.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–181's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched; this slice is only the
  two group-trips tests plus their guard.
- Ruff on the touched file still carries the pre-existing F841
  (`t1` in `test_group_isolation`) — untouched, out of scope.
- The four real-home `test_g1.db` copies this slice created
  (plus slice 181's) sit in
  `~/workspace/cap-sweep-scratch/s182/leaked/` and
  `~/workspace/cap-sweep-scratch/s181/leaked/` — all md5
  `4f767ec6cde8631cde8ef28c4765dbc1`; the real home's
  `group_trips/` dir is empty at slice end.
