# Caps sweep — slice 197: `SANDBOX_ROOT` becomes a PEP 562 lazy constant

## What this slice did

The queue named the one import-time home constant left in
`nomorals/tools/` (slice 196 census): `sandbox_code.py:41`
`SANDBOX_ROOT` froze `~/.nomorals/sandbox` at import time,
regardless of `NM_HOME`. It is now a PEP 562 lazy constant
(`__getattr__` + `_sandbox_root()` helper, the slices 179–181
group-trips/miniapps shape): `NM_SANDBOX_ROOT` wins when set,
else `nm_path("sandbox")` read at access time, so a home set or
moved after import is still honoured, and a reassignment of the
name still wins. The unset default is byte-identical to the old
path. The slice-169 lazy-constants guard inventory moves
22 names / 17 modules → **23 / 18**, updated in the same commit,
and its 4 tests pass. One existing test was re-pinned at the same
strength (`test_security_pass47.py`'s session-containment pin —
its `monkeypatch.setattr` on the name would have frozen the new
lazy constant). Five new pin tests; no other queue item touched
(the captcha.py XDG trio and models_provision.py:435/514 stay
classified leftovers, not this slice).

Worktree `~/workspace/nomorals-2.0-gc-s197`, base `cadb325c` (slice
196 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s197/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after and are restored (see
Real-home note below).

## Method

1. Read `docs/CAPS_SWEEP_SLICE196.md` and followed the home-seam
   fix shape, then censused every use of `SANDBOX_ROOT` in the
   tree (readers, writers, import-time readers, explicit-path
   callers) and the `nm_path` semantics for the correct subpath.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the module fresh and read the constant, then move
   `NM_HOME` in-process and re-read.
3. Wrote the pin tests FIRST (one new test file, 5 pins) and
   proved they FAIL on pristine base (`git archive cadb325c`,
   `base-wt/`, only the new test file copied in).
4. Fixed production at the cause, re-ran the probe (before/after
   + NM_HOME-unset tail + NM_SANDBOX_ROOT override leg), the pins,
   the guard, the sandbox neighbour tests (3× plain + 1×
   isolated, before and after), the standard 9-file neighbour
   set, ruff, the census regen, and doctor.

## Census — the site and every caller

### The site

| Site | Before (base) | Verdict |
|---|---|---|
| `tools/sandbox_code.py:41` `SANDBOX_ROOT = Path(os.environ.get("NM_SANDBOX_ROOT", str(Path.home() / ".nomorals" / "sandbox")))` | Import-time constant: `~/.nomorals/sandbox` frozen at import regardless of `NM_HOME`; `NM_SANDBOX_ROOT` already overrode it, also at import time only | **FROZEN — fixed** (PEP 562 lazy). Unset default byte-identical. |

The correct NM_HOME-relative path is `nm_path("sandbox")` —
`nm_home() / "sandbox"` — verified against `nm_path` semantics
(`nomorals/core/paths.py:25-27`: `NM_HOME` wins, default
`~/.nomorals`) and against the old literal
(`Path.home() / ".nomorals" / "sandbox"`): same subpath, no
deliberate move.

### Every caller / reader

| Use | Shape | Verdict |
|---|---|---|
| `sandbox_code.py:82` (now ~`:120`) `_session_dir()` → `_session_path(SANDBOX_ROOT, session)` | The per-session working dir under `<root>/work/<session>`; creates the dir. Read at call time through the bare module global | **Fixed at the source** — now calls `_sandbox_root()` (a bare global read inside the module would `NameError`, not trigger `__getattr__` — the miniapps/groups helper shape). |
| `sandbox_code.py:155` (now ~`:195`) `CodeInterpreter.__init__` → `self.root = Path(root) if root else SANDBOX_ROOT` | Default root when no explicit root is passed; `self.root` is a `Path` | **Fixed at the source** — now `Path(_sandbox_root())`, so `self.root` stays a `Path` exactly as before. An explicit `root=` argument is untouched and still wins. |
| `sandbox_code.py:38` `__all__ = ["CodeInterpreter", "register", "SANDBOX_ROOT"]` | Exported name; `from ... import SANDBOX_ROOT` and `import *` both trigger `__getattr__` | **Unchanged** — still exported. Ruff F822 (undefined name in `__all__`) silenced with a `noqa` + reason comment: the name is served by `__getattr__`, not defined statically. No F822 precedent exists in the tree; the noqa is the honest marker. |
| `nomorals/core/config.py:3132` `"NM_SANDBOX_ROOT": "direct:nomorals/tools/sandbox_code.py"` | Env-var registry entry mapping the var name to its owning module (documentation/index, not a read) | **Not a caller** — no change needed. |
| No other module imports `SANDBOX_ROOT` | Grep over the whole tree finds no other import | **No import-order trap** — nothing reads the constant at another module's import time. |
| `nomorals/agents/devon.py:1739`, `nomorals/agents/partner/runtime_build.py:304,306` | Construct bare `CodeInterpreter()` and run code | **Beneficiaries** — bare construction now lands sessions under `$NM_HOME/sandbox` instead of the real home. |
| `tests/test_security_pass47.py:61` | `monkeypatch.setattr(sc, "SANDBOX_ROOT", tmp_path)` in the session-containment pin | **Re-pinned** (see below) — that mechanism would freeze the new lazy constant (slice 166 trap); converted to `mock.patch.object`, same assertions, same strength. |
| `tests/test_caps_slice25.py:749-760` | Patches `run_sandboxed` / `MAX_OUTPUT` (not lazy names) and constructs `CodeInterpreter(root=tmp_path)` | **Unaffected** — explicit root still wins; `MAX_OUTPUT` is a real attribute, not a lazy constant. |

### Type note

The old constant was a `Path`; the lazy value is a `str` — the
shape every existing lazy constant uses (all 22 return `str` /
`int`), and the shape the guard's `EXPECTED_PATH` worker pins
(it compares against `str(NM_HOME / subdir / filename)`).
Internal consumers coerce with `Path(...)` (`_session_path` does
`Path(root)`; `CodeInterpreter.__init__` wraps in `Path(...)`),
so `CodeInterpreter().root` is still a `Path` and session dirs
are still `Path`s. External code doing `SANDBOX_ROOT / "x"`
would need `Path(SANDBOX_ROOT)` now — no such use exists in the
tree (verified by grep).

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s197/probe_before.py`
(`probe_before.txt`, `probe_override_before.txt`,
`probe_unset_base.txt`); after probe same script
(`probe_after.txt`, `probe_override_after.txt`,
`probe_unset_after.txt`). Sacrificial `HOME` + isolated
`NM_HOME` throughout; `nomorals.__file__` verified as the
worktree copy on every run.

| Case | before (base) | after |
|---|---|---|
| `SANDBOX_ROOT` at import, NM_HOME set | `<sac-HOME>/.nomorals/sandbox` — **`NM_HOME` ignored**; `in __dict__: True` | `<NM_HOME>/sandbox`; `in __dict__: False` |
| Post-import NM_HOME move | **Not followed** (still the sac-home path) | **Followed** (`<NM_HOME-moved>/sandbox`) |
| `CodeInterpreter().root` | Sac-home path, frozen after move | Under NM_HOME; follows the move |
| `_session_dir("default")` | `<sac-HOME>/.nomorals/sandbox/work/default` | `<NM_HOME>/sandbox/work/default` |
| `NM_SANDBOX_ROOT` set before import | Wins (`<custom>/…`), frozen after move | **Wins, still wins after an NM_HOME move** (precedence preserved, now read at access time) |
| NM_HOME unset | `<sac-HOME>/.nomorals/sandbox` | **Byte-identical** (`<sac-HOME>/.nomorals/sandbox`) |
| `dir(sc)` | lists it (real attribute) | **lists it** (via `__dir__`, the console/media lazy shape) |
| Type | `PosixPath` | `str` (see Type note above) |

## Diagnosis — the seam, and why this shape

- A call-time change would break the exported constant's
  semantics: `SANDBOX_ROOT` is a public module attribute that
  callers (and tests) read by name, so it needs the PEP 562
  lazy-constant treatment, not the slice-196 call-time shape —
  exactly as slice 196 classified it.
- The fix follows the slices 179–181 shape verbatim
  (`travel/groups.py::_default_dir`, `community/miniapps.py`):
  a `_sandbox_root()` helper that checks `globals().get(...)`
  first (reassignment wins), then the explicit env override
  (`NM_SANDBOX_ROOT`), then `nm_path("sandbox")`; a module
  `__getattr__` serving only that name; a `__dir__` returning
  `sorted(set(globals()) | set(__all__))` (the lazy-import
  modules' shape — the lazy-constant modules have no `__dir__`,
  but the slice brief names the `__getattr__` + `__dir__` shape
  and it makes the exported name discoverable).
- `tools/` (L5) importing `core.paths` (L1) is layer-clean, same
  as slices 194–196; `core.paths` imports only `os`/`pathlib`,
  so no cycle.
- The guard inventory update is the whole point of the guard's
  design (live-scan + pinned inventory): the live scan finds the
  new `__getattr__` name, so the inventory test fails until the
  pin is updated — `LAZY_CONSTANTS` gains
  `"nomorals/tools/sandbox_code.py": {"SANDBOX_ROOT"}` and
  `EXPECTED_PATH` gains the `("", "sandbox")` entry (a top-level
  dir under the home, not a `<subdir>/<filename>` pair — the
  empty subdir keeps the worker's `NM_HOME / subdir / filename`
  shape). 22 names / 17 modules → **23 / 18**. The worker's
  Phase A / Phase B / `mock.patch.object` legs cover the new
  name automatically from the pin.
- The `test_security_pass47.py` re-pin: the old
  `monkeypatch.setattr(sc, "SANDBOX_ROOT", tmp_path)` is exactly
  the slice-166 freeze mechanism — `setattr` writes the captured
  lazy value back as a permanent `__dict__` attribute. Converted
  to `mock.patch.object` (which deletes the override on exit),
  same assertions, same strength, comment cites this slice.
  Without the conversion the guard's `test_no_freezing_patch_site`
  fails on it. As a side effect the conversion also uses the
  file's previously-unused `mock` import (ruff F401 on it is
  gone).
- The `test_caps_slice25.py` pins on `MAX_OUTPUT` / `MAX_TIMEOUT`
  are untouched: those are real module attributes (a
  `register_cap` call and plain constants), not lazy constants.

## What changed

| File | Change |
|---|---|
| `nomorals/tools/sandbox_code.py` | `SANDBOX_ROOT` import-time constant → `_sandbox_root()` helper + PEP 562 `__getattr__` + `__dir__`; `_session_dir` and `CodeInterpreter.__init__` read the helper (wrapping in `Path(...)` where a `Path` is needed); `from ..core.paths import nm_path`; `__all__` F822 noqa with reason. |
| `tests/test_lazy_constants_guard.py` | Guard inventory 22/17 → **23/18** (`LAZY_CONSTANTS` + `EXPECTED_PATH` + the two "17 modules" docstrings + the inventory comment). |
| `tests/test_security_pass47.py` | `test_session_dir_helper_contained`: `monkeypatch.setattr` → `mock.patch.object` (re-pin, same strength, cites slice 197). |
| `tests/test_sandbox_root_slice197.py` | New file: 5 NM_HOME pin tests (fresh-process follow + move + reassignment-wins + mock.patch leg; unset-default byte-identical; NM_SANDBOX_ROOT-wins; in-process `_session_dir` consumer pin; in-process mock.patch-object laziness pin). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,280 → **53,285** (+5 pin tests), test files 2,557 → **2,558** (+1 new test file), total lines 2,262,582 → **2,262,795**, `nomorals/` lines 1,472,151 → **1,472,180**; total files 5,864 → **5,865**. Date/branch → 2026-12-19 `feat/games-classes-improve-slice197`. |
| `docs/CAPS_SWEEP_SLICE197.md` | This doc. |

No `.py` file was added or removed between regen and commit
(the new test file and the re-pin were in place before regen ran).

### The new tests — fail-on-base verified

All five new tests were run in a pristine base extraction
(`git archive cadb325c`, `~/workspace/cap-sweep-scratch/s197/base-wt`,
only the new test file copied in): they FAIL there
(`newtests_base.txt` — all 5 FAILED) and PASS after the fix
(`newtests_after.txt`, exit 0, 5/5; 9/9 with the 4 guard tests).
One pin-test bug class was avoided during verification (not a
production bug): the first ruff pass on the new pin file flagged
an unused `tempfile` import, a `%`-format (UP031), and three
Yoda-condition asserts (SIM300 — ruff treats the ALL-CAPS
`SANDBOX_ROOT` as a constant on the left); all fixed in the file
before committing, and the pin file is ruff-clean now.

## Before / after

### Neighbour tests for the touched files (3× plain + 1× isolated)

`test_caps_slice25.py`, `test_security_pass47.py`,
`test_windows_resource_import.py`, `test_lazy_constants_guard.py`,
plus the new `test_sandbox_root_slice197.py` in the after runs.

| | before (×3, identical) | after (×3 plain + 1 isolated, identical) |
|---|---|---|
| collected | 55 | **60** (+5 pin tests) |
| passed / failed / skipped | 54 / 1 / 0 | **59 / 1 / 0 — identical failure set** |

The 1 failure is pre-existing at base, same test before and
after: `test_security_pass47.py::test_security_tools_carry_capabilities`
(`TypeError: _CapFake.register() got an unexpected keyword
argument 'result_protocol'` — a fake-registry signature drift,
unrelated to this slice). Untouched by this slice.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (plain) | after (plain) | after (isolated) |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1** | **249 / 0 / 1** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same | same |

Note: slice 196's 9-file run showed the live-archiveorg failure
(`test_8_archiveorg_film_search_live` — live Archive.org search
returned no candidates); in this slice's runs the live test
passed in all three runs (before and after), so the set is
249/0/1 throughout. That is live-service flakiness, not a code
change — before and after are identical.

### Slice-169 guard test (inside the neighbour-after runs)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** (with the new 23rd name covered) |

The guard's fresh-interpreter worker now imports 18 modules and
pins `SANDBOX_ROOT` under NM_HOME=A then B, plus the
`mock.patch.object` leg for it.

### Ruff on touched files

4 files (1 production + the guard + the re-pinned test + the new
pin test file):

- Before (base blobs via `git show cadb325c:` + `--stdin-filename`,
  so the repo config applies): **9 findings** (sandbox_code
  F401 ×2 + SIM105 ×1; test_security_pass47 I001 ×4 + F401 ×2
  incl. the unused `mock` import), **0** on the guard.
- After: **8 findings — the same set minus one, all
  pre-existing**: sandbox_code F401 ×2 + SIM105 ×1 (unchanged);
  test_security_pass47 I001 ×4 + F401 ×1 (the `mock` F401 is
  gone — the re-pin now uses `mock`); guard **0**; new pin file
  **0**. The one new finding this slice introduced
  (sandbox_code F822, `SANDBOX_ROOT` in `__all__` with no static
  definition) is silenced with a `noqa` + reason comment on the
  `__all__` line — the name is served by `__getattr__`, and
  there is no F822 precedent in the tree to follow instead.
- The 8 remaining findings are pre-existing style debt,
  untouched by this slice.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,280 → **53,285** (+5 pin tests), test files 2,557 →
**2,558** (+1 new test file), total files 5,864 → **5,865**,
total lines 2,262,582 → **2,262,795** (+213 counted),
`nomorals/` lines 1,472,151 → **1,472,180** (+29 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice197`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,280`, `2,262,582`, `1,472,151`,
`slice196` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s197/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s197/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~257 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 63.8GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–196. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s197/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`<base-wt>` for the base checks) from inside the worktree with a
`nomorals.__file__` guard asserting the worktree copy. No run
resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` were snapshotted before the
work (8,682 files). The fail-on-base pin run created one empty
leaked directory — `~/.nomorals/sandbox/work/probe197` (the
in-process `_session_dir` pin on frozen base created the session
dir under the real home) — per the slice-57 lesson it was moved
(not deleted) to
`~/workspace/cap-sweep-scratch/s197/realhome_leaked/`; the file
snapshot diff after the move is identical. Final diff vs the
before snapshot: identical. Nothing else in the real home moved.

## Leftovers

- `nomorals/tools/captcha.py:531,1168,1310` — the XDG config-dir
  trio (slice 196 classification): deliberate config location;
  unify under `nm_path("data", "captcha", …)` only if the team
  decides captcha state belongs under the data home.
- `nomorals/tools/models_provision.py:435` — HF hub cache
  third-party default; `:514` detection probe. Not nomorals-home
  defaults.
- The old `~/.nomorals/sandbox` location is **not migrated**:
  a bare default now looks under `$NM_HOME/sandbox`; existing
  sessions at the old location stay reachable via an explicit
  path (`CodeInterpreter(root=...)`) or `NM_SANDBOX_ROOT`
  (same treatment as slices 194–196).
- Ruff's 8 pre-existing findings on the touched files
  (sandbox_code F401 ×2 + SIM105, test_security_pass47 I001 ×4
  + F401 ×1) — pre-existing style debt, not this slice's
  home-seam fix.
- The 1 pre-existing neighbour failure
  (`test_security_tools_carry_capabilities` — `_CapFake`
  `result_protocol` drift) and the live-Boomplay 9-file skip —
  all pre-existing at base, unrelated, untouched.
- The tools/ home census is now complete: with `SANDBOX_ROOT`
  lazy, every genuine home fallback in `nomorals/tools/` honours
  NM_HOME, except the three classified leftovers above
  (captcha XDG trio, HF cache/probe).

## Files changed

- `nomorals/tools/sandbox_code.py` — `SANDBOX_ROOT` via PEP 562
  lazy `__getattr__` + `_sandbox_root()` helper.
- `tests/test_lazy_constants_guard.py` — guard inventory 22/17 →
  23/18.
- `tests/test_security_pass47.py` — session-containment pin
  re-pinned to `mock.patch.object`.
- `tests/test_sandbox_root_slice197.py` — new, 5 NM_HOME pin tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE197.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s197/` —
  `probe_before.py` / `probe_before.txt` /
  `probe_override_before.txt` / `probe_unset_base.txt` (base
  reproduction), `probe_after.txt` / `probe_override_after.txt` /
  `probe_unset_after.txt` (after probe),
  `realhome_before.txt` / `realhome_after_basepins.txt` /
  `realhome_after_basepins2.txt` (real-home snapshots — see
  Real-home note), `realhome_leaked/` (the leaked `probe197`
  session dir, moved not deleted), `newtests_base.txt` /
  `newtests_base.xml` (pin tests fail on base, 0/5),
  `newtests_after.txt` / `newtests_after.xml` (pins + guard pass,
  9/9), `neighbours_before_{1,2,3}.txt/.xml` (55: 54/1/0 ×3),
  `neighbours_after_{1,2,3}.txt/.xml` +
  `neighbours_after_iso.txt/.xml` (60: 59/1/0),
  `neighbours9_before.txt/.xml` (250: 249/0/1),
  `neighbours9_after.txt/.xml` (250: 249/0/1) +
  `neighbours9_after_iso.txt/.xml` (250: 249/0/1),
  `ruff_before_findings.txt` / `ruff_after_findings.txt` /
  `ruff_after2_findings.txt` (9 base → 8 after, all pre-existing
  apart from the F822 noqa), `stale_after.txt` /
  `stale_after.xml` (7/7), `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~257 s, 14 ✓ / 8 ✗),
  `nm_home_doctor/` (fresh doctor home), `iso_home/` +
  `iso_nmhome/` (isolated pytest homes), `fakehome/` + `nmhome/`
  + `nmhome_moved/` + `custom_sandbox/` (sacrificial probe
  homes), `base-wt/` (pristine-base extraction at `cadb325c`
  used for the fail-on-base check and the before probes),
  `tmp/` (pytest TMPDIR).
