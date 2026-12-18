# Caps sweep — slice 141: close the 6 dynamic imports, layering goes green

## What this slice did

`test_dynamic_imports_are_frozen` was the LAST remaining failure in
`tests/test_layering.py` — and therefore the only thing standing
between `test_16_layering_green` and green. Slice 140 made `test_16`
report its real verdict; it failed naming exactly these 6 dynamic
imports. This slice closes all 6, one by one, with per-item evidence:

- **Removed for real (4)** — converted to static imports, with
  behaviour probes proving nothing changed and no cycle appears:
  `characters/store.py`, `media/synth_backend.py`, `tools/ta.py`,
  `finance/standalone.py`.
- **Allow-listed with proof (2)** — kept dynamic only where the
  dynamic import is genuinely necessary, with the proof recorded
  per item below and in the `KNOWN_DYNAMIC_IMPORTS` comment:
  `identity/service.py` (L1 cannot statically import the L4
  scheduler; no job factory exists), `visuals/standalone.py`
  (the dynamic import IS the per-module importability probe).

No test assertion was weakened, nothing was skipped, and the
frozen test still fails on any NEW dynamic import and on any stale
allow-list entry. After the fix the whole layering file goes green
(34/34) and `test_16_layering_green` passes too — see verification.

Worktree `~/workspace/nomorals-2.0-gc-s141`, base `7fc7f74e`
(slice 140 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s141/tmp`.

**Baseline note.** The first baseline attempt ran in the worktree
itself and was killed mid-run: edits landed while the layering
file was still running, which would have contaminated the before
numbers (a pin test importing an edited module mid-run). The
worktree was untouched by that attempt (only the intended edits,
made after the kill), and the true baseline was re-run from a
pristine base extraction (`~/workspace/cap-sweep-scratch/s141/base-wt`,
via `git archive` at `7fc7f74e` — verified 0 "Slice 141" mentions,
no new test file). All before-numbers below come from that
extraction. The killed attempt contributed no numbers.

## Method

1. Read `tests/test_layering.py` first: `scan_dynamic_imports`
   records every `importlib.import_module` / `__import__` call whose
   first argument is a literal string, an f-string (interpolated
   parts recorded as `{...}`), and whose target contains
   `"nomorals"` or starts with `"."`; the audited loaders
   (`tools/registry.py`, `llm/providers/registry.py`) are exempt.
   `test_dynamic_imports_are_frozen` fails on any pair in the scan
   but not in `KNOWN_DYNAMIC_IMPORTS`, and on any frozen pair that
   stops occurring (stale check, file-existence guarded).
2. Re-measured at base with the test's own scan function
   (`probe_dynamic.py`, `~/workspace/cap-sweep-scratch/s141/`):
   30 seen, 6 new, 0 stale — the exact 6 slice 140 reported,
   confirmed, not trusted blindly:
   - `nomorals/characters/store.py`: `import_module('nomorals.core.paths')`
   - `nomorals/finance/standalone.py`: `import_module('..connectors.{...}')`
   - `nomorals/identity/service.py`: `import_module('nomorals.scheduler.unified_scheduler')`
   - `nomorals/media/synth_backend.py`: `import_module('nomorals.core.paths')`
   - `nomorals/tools/ta.py`: `import_module('nomorals.connectors.registry')`
   - `nomorals/visuals/standalone.py`: `import_module('.{...}')`
3. For each of the 6, read the call site and its surroundings,
   checked the layer arithmetic with the test's own
   `module_layer` / `layer_of_dotted`, checked for import cycles
   by reading the target module's imports, and ran a behaviour
   probe BEFORE the fix (`probes_base.py`) capturing the exact
   behaviour to reproduce after.
4. Removed 4, allow-listed 2 with per-item proof (below), added
   2 pinning tests, re-ran the probes after and diffed them.

## The 6 items, one by one

### 1. `characters/store.py:16` — REMOVED (static import)

The site: `default_character_dir()` resolved the data home through
`__import__("nomorals.core.paths", fromlist=["nm_home"]).nm_home()`.
`nomorals/core/paths.py` is stdlib-only (`os`, `pathlib`) — it
imports nothing from `nomorals` at all, so no cycle can exist; and
characters is L4 importing core L1, strictly downward. The
`__import__` was a lazy pattern with no reason behind it: nothing
in this module is import-time sensitive to `core.paths`.

Fix: top-level `from ..core.paths import nm_home`, call site now
`str(nm_home())`. No other change.

Evidence: probe P1 before/after identical — `NOMORALS_DATA_DIR`
set → `/tmp/s141-probe-home/characters`, unset →
`~/.nomorals/characters`, and a `CharacterStore` save/get
round-trip on a tmp dir returns the same character (`Probe`).
The layering scan itself is the no-new-cycle proof (the static
import is L4 → L1).

### 2. `media/synth_backend.py:196` — REMOVED (static import)

The site: `install_soundfont()` resolved the install dir through
`__import__("nomorals.core.paths", fromlist=["nm_path"]).nm_path("soundfonts")`
when no `dest_dir` was given. Same shape as item 1: `core.paths`
is stdlib-only, media is L4 → core L1, downward, no cycle. The
module already statically imports two other `core` leaves at top
level (`..core.logging_setup`, `..core.profile`), so the lazy
`__import__` was inconsistent with its own neighbours, not a
deliberate guard.

Fix: top-level `from ..core.paths import nm_path`, call site now
`nm_path("soundfonts")`.

Evidence: probe P2 before/after identical — with `urlretrieve`
stubbed and the soundfont checksum stubbed to match, both runs
return the installed path under `nm_path("soundfonts")`
(`.../soundfonts/GeneralUser-GS.sf2`, file exists). The only diff
between the two probe outputs is the random `TemporaryDirectory`
suffix in the path.

### 3. `tools/ta.py:869` — REMOVED (static function-level import)

The site: `_probe_connector()` did
`from importlib import import_module` then
`import_module("nomorals.connectors.registry")` and called
`registry.create_connector(source, vault)`. The registry imports
only `..accounts.vault`, `..core.http`, `..core.logging_setup`
and its own `.base` — nothing that imports `tools`, so no cycle;
and `tools.ta` is pinned L5 while `connectors` is L5, so the
static import is same-layer and layering-clean. The dynamic form
bought nothing: the import was already function-level (lazy), and
it stays function-level.

Fix: `from ..connectors.registry import create_connector` inside
`_probe_connector`, then `conn = create_connector(source, vault)`.
Same laziness, same call, no `importlib`.

Evidence: probe P3 before/after identical — live connector →
`{'source': 'binance', 'status': 'live', 'detail': ''}` with
`create_connector` called as `('binance', <vault>)`; a raising
connector → `{'status': 'not probed', 'error': 'RuntimeError: boom'}`;
a locked vault → `{'status': 'not probed', 'error': 'vault unavailable: locked'}`.
The pin test `test_tools_ta_composition_pin` still passes (see
layering after-run).

### 4. `finance/standalone.py:301` — REMOVED (static per-rail imports)

The site: `_backends_section()` looped over the fixed rails tuple
`("mono", "binance", "coinbase", "exness", "wise", "paystack")`
and did `importlib.import_module(f"..connectors.{rail}", __package__)`,
then discovered the class by `dir()` pattern-matching
(`name.endswith("Connector") and name.lower().startswith(rail)`).
The rail set is fixed data and every class name is stable —
measured at base, the discovery picks exactly
`MonoConnector`, `BinanceConnector`, `CoinbaseConnector`,
`ExnessConnector`, `WiseConnector`, `PaystackConnector` — so the
dynamic dispatch is replaceable by naming each class directly.
`finance/standalone.py` is pinned L5 and `connectors` is L5, so
the static imports are same-layer; each connector module imports
only core/connectors-internal leaves (plus `paystack` →
`finance.mandate`, L4 — no cycle back to `standalone`).

Fix: an if/elif chain inside the per-rail `try`, each branch a
function-level static import of the concrete class
(`from ..connectors.mono import MonoConnector`, etc.), with an
`ImportError` for an unknown rail (unreachable — the tuple is
fixed — marked `pragma: no cover`). The per-rail `try/except`
is untouched, so a per-rail import failure still reports
per-rail instead of failing the whole status read; the
`import importlib` inside the loop is gone.

Evidence: probe P4 before/after identical — the class-selection
list names the same six classes, and `_backends_section` with a
stubbed `open_vault` returning a bare `object()` reports the
identical per-rail error dict for all six rails
(`'object' object has no attribute 'list_all'`, the vault stub
failing inside each connector's `status()` at the same point).
The pin test `test_finance_standalone_composition_pin` still
passes (see layering after-run).

### 5. `identity/service.py:571` — ALLOW-LISTED (genuinely necessary)

The site: `ensure_identity_expiry_job()` — the unified-scheduler
branch — does `importlib.import_module("nomorals.scheduler.unified_scheduler")`
and constructs `unified.UnifiedJob(job_id=..., kind="organ_tick", ...)`.
The in-code comment already states the reason; this slice proved
it instead of trusting it:

- **Layer inversion, proved with the test's own functions:**
  `module_layer(identity/service.py) == 1`,
  `layer_of_dotted("nomorals.scheduler.unified_scheduler") == 4`.
  A static import would be a new upward violation in
  `test_no_upward_imports` (L1 → L4). The module is the L1
  identity organ; it cannot reach up to the L4 scheduler organ.
- **No other route to the job:** `UnifiedScheduler` offers no job
  factory — measured: none of `new_job` / `build_job` /
  `make_job` / `create_job` exists on it; `add_job` takes a
  `UnifiedJob` instance. The scheduler object passed in exposes
  no method that builds a job from kwargs.
- **Duck-typing is out:** jobs persist through
  `dataclasses.asdict` (`UnifiedJob.to_dict`, used by the
  scheduler's `save` at `unified_scheduler.py:505`) — a
  duck-typed stand-in would raise `TypeError` at save time. Only
  a real `UnifiedJob` survives, and it lives only in the L4 organ.
- **The dynamic contract is the established one:** the same
  dotted-name loading the tool registry uses (the exempted
  loaders), for the same reason — a low layer reaching a higher
  organ it must not statically import.

Fix: added
`("nomorals/identity/service.py", "nomorals.scheduler.unified_scheduler")`
to `KNOWN_DYNAMIC_IMPORTS` with the proof in the comment. The
call site is untouched.

Evidence: probe P5 before/after identical — the layer arithmetic
(1 vs 4), the empty factory-method list, and the live
`add_job` branch: `ensure_identity_expiry_job(UnifiedScheduler(store_path=None))`
returns a real `UnifiedJob` (`kind=organ_tick`,
`name=identity expiry reminder`), and a second call returns the
same object (churn-free). The pair still occurs in the scan, so
the frozen test's stale check does not fire.

### 6. `visuals/standalone.py:79` — ALLOW-LISTED (genuinely necessary)

The site: `_module_states()` iterates the `_MODULES` tuple
(`annotations`, `bridge`, `codegraph`, …) and does
`importlib.import_module(f".{name}", __package__)` per module,
recording `{"ok": True}` or `{"ok": False, "error": ...}`.
The dynamic import IS the probe: the function's whole job is to
report, per module, whether that sibling imports cleanly. A
static import cannot express "import this and tell me if it
failed" — it would raise at `visuals_status` time instead of
reporting, and a single broken sibling would take down the whole
status read. The target is computed from data (the tuple), and
the shape already has precedent in the frozen set
(`media/__init__.py` and `voice/vits/__init__.py`, both
`".{...}"` for lazy sub-engine access).

Fix: added `("nomorals/visuals/standalone.py", ".{...}")` to
`KNOWN_DYNAMIC_IMPORTS` with the proof in the comment. The call
site is untouched.

Evidence: probe P6 before/after identical — baseline states all
`ok: True`; with `_MODULES` monkeypatched to include a bogus
sibling, the probe reports `{'ok': False, 'error':
"ModuleNotFoundError: No module named 'nomorals.visuals.no_such_module_xyz'"}`
for that module while the real siblings still report ok, and
`visuals_status()` still returns `ok: True`. That isolation is
exactly what a static import would destroy.

## What changed

| File | Change |
|---|---|
| `nomorals/characters/store.py` | `__import__("nomorals.core.paths")` → top-level `from ..core.paths import nm_home`. |
| `nomorals/media/synth_backend.py` | `__import__("nomorals.core.paths")` → top-level `from ..core.paths import nm_path`. |
| `nomorals/tools/ta.py` | `import_module("nomorals.connectors.registry")` → function-level `from ..connectors.registry import create_connector`. |
| `nomorals/finance/standalone.py` | Dynamic per-rail `import_module(f"..connectors.{rail}")` + `dir()` class discovery → static per-rail imports of the six named `*Connector` classes inside the existing per-rail `try`. |
| `tests/test_layering.py` | 2 pairs added to `KNOWN_DYNAMIC_IMPORTS` with per-item proof comments (identity, visuals). No assertion touched. |
| `tests/test_slice141_dynamic_imports.py` | **New.** 2 tests pinning this slice's outcome (see below). |
| `docs/CAPS_SWEEP_SLICE141.md` | This doc. |

No production behaviour changed (probes P1–P6 identical
before/after); no pin changed; no assertion weakened.

### The new tests

`tests/test_slice141_dynamic_imports.py` (2 tests, one shared
`setUpClass` scan, ~25 s — one full-tree AST pass):

- `test_removed_dynamic_imports_are_gone` — the 4 removed pairs
  must be absent from `scan_dynamic_imports()`.
- `test_allowlisted_dynamic_imports_occur_and_are_frozen` — the 2
  allow-listed pairs must still occur in the scan AND be present
  in `KNOWN_DYNAMIC_IMPORTS` (so a future removal of either
  import also fails loudly via the stale check, instead of
  silently leaving a dead allow-list entry).

**Fail-on-base.** Proven in the pristine base extraction
(`base-wt`, `git archive` at `7fc7f74e`, test file copied in):
both tests FAIL there (`slice141_base.txt` / `.xml`, exit 1 —
`test_removed_dynamic_imports_are_gone` and
`test_allowlisted_dynamic_imports_occur_and_are_frozen`), and
both PASS after (`slice141_after.txt` / `.xml`, 2 passed,
exit 0). The tests pin the outcome; they do not merely assert
a value.

## Before / after

### `test_dynamic_imports_are_frozen` / `tests/test_layering.py` (34 tests)

| | before (base `7fc7f74e`, pristine extraction) | after |
|---|---|---|
| passed / failed | 33 / 1 | **34 / 0 — the file is green** |
| failure | `test_dynamic_imports_are_frozen` — the exact 6 (failure output captured in `layering_before.txt`) | none — `34 passed` (`layering_after.txt` / `.xml`) |
| elapsed | 644 s wall (642.0 s pytest; slower than slice 140's 340 s — the extraction run shared the cell with concurrent pytest work, including the new-test base run and other agents' games-slice runs) | **551 s wall (549.3 s pytest)** |

### `test_16_layering_green` alone

| | before | after |
|---|---|---|
| result | FAIL — **`subprocess.TimeoutExpired` (600.0 s)**, not the AssertionError slice 140 saw: in this contended cell the layering subprocess needs ~642 s, over the 600 s default, so it is killed before it can report. The timeout is an environment artifact, not a code verdict — the direct layering run above is the real before-verdict (33/1, the 1 being the frozen test). | **PASS** — `1 passed`, no knob override needed (`test16_alone_after.txt` / `.xml`) |
| elapsed | 604 s (killed at the 600 s subprocess timeout) | **483 s** (482.5 s pytest) — inside the 600 s default with 117 s headroom |

### Neighbours (9 files)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine extraction) | after (worktree) |
|---|---|---|
| collected | 248 | 248 |
| passed / failed / skipped | 244 / 3 / 1 | **248 / 0 / 1** |
| failures | `test_dynamic_imports_are_frozen`; `test_16_layering_green` (TimeoutExpired, 600 s); `test_8_archiveorg_film_search_live` (live Archive.org search returned `[]` in the full run — a live-network flake: it passes alone at base in 7 s, `test8_alone_base.txt`, exit 0) | **none** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable, http_403) | **identical name** |
| elapsed | 1541 s | **1003 s** |

Zero occurrences of `TimeoutExpired` in the after-run log. No new
failure was introduced — and no slots flake appeared in either run
this slice.

### Own tests (touched modules)

`test_characters.py`, `test_label_slice4.py`,
`test_ta_standalone.py`, `test_finance_standalone.py`,
`test_identity_life_people_standalone.py`,
`test_visuals_standalone.py` (+ the new
`test_slice141_dynamic_imports.py`: 2 failed on base, 2 passed after).

| | before (pristine extraction) | after (worktree) |
|---|---|---|
| 5 files (characters, label_slice4, finance_standalone, identity_life_people_standalone, visuals_standalone) | 101 tests, 93 passed / **8 failed** | 101 tests, 93 passed / **8 failed — identical failure names** |
| `test_ta_standalone.py` (needs pandas — absent from `~/.venv-s10`, present as system pandas 2.1.4 via `PYTHONPATH=/usr/lib/python3/dist-packages`) | 25 tests, 25 passed | 25 tests, 25 passed |
| failures (both runs, identical) | `test_label_slice4.py`: `test_resolve_voice_default_bank`, `test_resolve_voice_character_with_installed_model`, `test_soundfont_status_reports_real`, `test_run_label_flagship_blend_and_fluidsynth`, `test_produce_beat_uses_fluidsynth`, `test_fluidsynth_harmony_level_matches_dsp`, `test_fluidsynth_harmony_covers_the_whole_song`, `test_rvc_wiring_converts_through_sing` — all fluidsynth / RVC / voice-bank environment gaps in this cell (missing binary/models), pre-existing at base, unrelated to the `__import__` → static-import swap (which the P2 probe covers directly) | identical 8 names |

The 6 behaviour probes (P1–P6, `probes_base.txt` vs
`probes_after.txt`) are identical before/after apart from the
random `TemporaryDirectory` suffix in P2's returned path.

### Ruff on touched files

- Before (pristine base extraction): **15 errors** — F401 ×6,
  I001 ×4, SIM108 ×2, SIM102 ×1, SIM105 ×1, UP035 ×1
  (`ruff_before.txt`).
- After (worktree): **15 errors — identical codes and counts**
  (`ruff_after.txt`, `ruff_before_codes.txt` vs
  `ruff_after_codes.txt` diff empty). No new ruff error was
  introduced; the pre-existing ones were left alone. (Line numbers
  in `tests/test_layering.py` shifted by the added comment block;
  the codes are unchanged.)

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s141/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s141/tmp`.

- Exit code: **0**, single attempt, 315 s (~5.3 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–140.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s141/doctor.log`.

## Leftovers

- The layering file still takes ~550 s in this cell (549.3 s
  pytest after, 642.0 s before — both contention-inflated; slice
  140 measured 340 s on a quieter cell). The 600 s timeout has
  only ~50 s of headroom over the after-run and went over it in
  the contended before-run (`test_16` timed out at base for that
  reason, not for a code verdict). If the cell stays this busy,
  the file will need the real speedup of the pin tests (shared
  imports) or a higher default — a slice of its own, not this one.
  The env knob (`NM_LAYERING_SUBPROCESS_TIMEOUT_S`) lets a slower
  box raise it without an edit.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's
  side finding, proven pre-existing on a pristine base worktree).
  This slice's 2 new tests widen the gap by 2, as slices 112–140's
  tests did by 1–2 each. Re-deriving the census is a docs-census
  job of its own, not part of this slice.

## Files changed

- `nomorals/characters/store.py` — static `nm_home` import (4 lines: 2+/2−).
- `nomorals/media/synth_backend.py` — static `nm_path` import (3 lines: 2+/1−).
- `nomorals/tools/ta.py` — static `create_connector` import in `_probe_connector` (8 lines: 5+/3−).
- `nomorals/finance/standalone.py` — static per-rail connector imports (39 lines: 35+/4−).
- `tests/test_layering.py` — 2 pairs added to `KNOWN_DYNAMIC_IMPORTS` with proof comments (18 insertions).
- `tests/test_slice141_dynamic_imports.py` — **new** (2 tests).
- `docs/CAPS_SWEEP_SLICE141.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s141/` —
  `base-wt/` (pristine-base extraction at `7fc7f74e` via
  `git archive`), `probe_dynamic.py`, `probes_base.py`,
  `probes_base.txt` / `probes_after.txt`, `layering_before.txt` /
  `.xml` (34: 33/1, 644 s), `test16_alone_base.txt` / `.xml`
  (TimeoutExpired, 604 s), `neighbours_before.txt` / `.xml`
  (248: 244/3/1, 1541 s), `test8_alone_base.txt` / `.xml`
  (live flake passes alone, 7 s), `slice141_base.txt` / `.xml`
  (2 failed), `slice141_after.txt` / `.xml` (2 passed),
  `own_before.txt` / `.xml` (101: 93/8, 140 s),
  `own_ta_before.txt` / `.xml` (25 passed),
  `own_after.txt` / `.xml` (101: 93/8, 141 s),
  `own_ta_after.txt` / `.xml` (25 passed),
  `layering_after.txt` / `.xml` (34: 34/0, 551 s),
  `test16_alone_after.txt` / `.xml` (1 passed, 483 s),
  `neighbours_after.txt` / `.xml` (248: 248/0/1, 1003 s),
  `ruff_before.txt` / `ruff_after.txt` (+ code-count diffs, 15
  errors, identical), `doctor.log` (exit 0, single attempt,
  315 s), `nm_home/` (fresh doctor home), `baseline.sh` /
  `baseline.log` (killed contaminated attempt — edits landed
  mid-run, contributed no numbers), `baseline-base.sh` /
  `baseline-base.log` (true baseline driver), `own_after.sh` /
  `own_after.log`, `own_before.sh` / `own_before.log`,
  `verify.sh` / `verify.log` (after-run driver).
