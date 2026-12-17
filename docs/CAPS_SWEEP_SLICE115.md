# Caps sweep — slice 115: the `builders/` entry-point-vs-library split (2 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–114
worked them down to **57**, all class (b). This slice executes the
slice-109 "split `builders/` into entry-point vs library" redesign
that slice 114 diagnosed and left over: the 2 violations that reach
the `nomorals.builders` package (L7) for the same four names. The
violation count drops 57 → **55**. The fix is a 7-pin chain (the
library half pinned below L7) + 2 import re-points at the submodules
(same names, same objects — verified by probe). No other debt group
was touched (not the L4 → L5 bulk of 50, nor the 5
`cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s115`, base `9324a52e`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s115/tmp`.

Note on the first attempt: a previous agent was killed by a runtime
restart after doing only baseline measurement; it committed nothing
and left the worktree clean at base. Its scratch survived, but not
all of it was usable — `diagnose.txt` was empty (0 bytes) and
`neighbours_before.txt` was a 7-byte stub — so every baseline number
in this doc was re-measured from scratch in this attempt
(`diagnose.py` / `dump_violations.py` were reused after reading them;
the regenerated `upward_violations_before.txt` matched the first
attempt's file line for line before it was overwritten).

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s115/upward_violations_before.txt`):
   **57 unique lines** (58 lines in the file: one header line).
   Both builders lines are present at the same file:line as slice
   114 recorded — confirmed, not trusted blindly.
2. Diagnosed with the test's own scan functions
   (`diagnose.py`, `pin_check.py` in the scratch dir): for every
   `builders/` module, its static `nomorals` imports (with layers),
   its `max_imported`, and every static importer (with layer). Every
   leg of the slice-114 plan was re-verified, including its three
   rejections — two of them with corrected evidence (see below).
3. Simulated the full chain before editing (`simulate.py`, the
   slice-112/113/114 shape): pins applied to the test's own
   `MODULE_PINS` in memory, full scan run, pin rule checked per
   module with post-re-point importers, re-pointed lines checked.
   Simulation: 57 → 55, exactly the 2 builders lines removed,
   0 added.
4. Implemented pins + re-points, then proved behaviour unchanged
   with identity probes, the two re-pointed legs run live, and
   before/after runs of the neighbour set and the touched modules'
   own test files.

## The builders chain — per-module diagnosis

The four names both importers need live in two library modules:

| Name | Home |
|---|---|
| `KINDS` | `builders/scaffold.py:40` |
| `describe` | `builders/scaffold.py:193` |
| `scaffold` | `builders/scaffold.py:233` |
| `build_and_verify` | `builders/verify.py:210` |

The scan attributes `from ..builders import X` to the *package*
(`nomorals.builders`, L7), not the submodule actually bound — the
slice-109 mechanical re-point shape. The two violations:

| # | Source (file:line) | L | Target | L | Imported names |
|---|--------------------|---|--------|---|---------------|
| 1 | `tools/builders.py:41` | 4 | `nomorals.builders` | 7 | `KINDS, build_and_verify, describe, scaffold` |
| 2 | `agents/partner/runtime_system.py:6369` | 5 | `nomorals.builders` | 7 | `KINDS, build_and_verify, describe, scaffold` |

`tools/builders.py:41` is inside `register()` — the `build_project`
brain tool (kinds/describe/scaffold/verify, the full lifecycle).
`runtime_system.py:6369` is inside `_control_build()` (on
`RuntimeSystemMixin`) — the `/build` chat command ("Same organ as
CLI `nm build` and the `build_project` brain tool"). Both
load-bearing: the tool surface and the chat surface over the template
pipeline. All four names are used in both modules (verified by grep:
`KINDS`/`describe`/`scaffold`/`build_and_verify` at
`tools/builders.py:71,76,91,99` and
`runtime_system.py:6401,6412,6431,6449`).

### The library half — imports, importers, chosen layer

Every `builders/` library module was verified core-only-or-sibling
by the test's own scan (`diagnose.txt`):

| Module | Own `nomorals` imports (`max_imported`) | Static importers (layer) | Pin | Pin rule |
|---|---|---|---|---|
| `builders.export` | `core.errors`, `core.logging_setup` (1) | `builders.deliver` (7), `builders.verify` (7→4) | **L1** | 1 <= 1 <= 4 ✓ |
| `builders.install` | `core.errors`, `core.logging_setup`, `core.policy` (1) | `builders.verify` (7→4) | **L1** | 1 <= 1 <= 4 ✓ |
| `builders.run` | `core.errors`, `core.logging_setup` (1) | `builders.smoke` (7→1), `builders.verify` (7→4), `cmdline.commands.benchmark` (7) | **L1** | 1 <= 1 <= 1 ✓ |
| `builders.smoke` | `core.errors`, `core.logging_setup`, `.run` (1) | `builders.verify` (7→4), `cmdline.commands.benchmark` (7) | **L1** | 1 <= 1 <= 4 ✓ |
| `builders.style` | none (0) | `builders.deliver` `:128` lazy (7), `builders.verify` `:145` lazy (7→4) | **L1** | 0 <= 1 <= 4 ✓ |
| `builders.scaffold` | `core.errors`, `core.logging_setup`, `core.text` `:147` lazy (1) | `builders.verify` (7→4), `cmdline.commands.benchmark` (7), + `tools/builders` (4) and `runtime_system` (5) after re-point | **L4** | 1 <= 4 <= 4 ✓ |
| `builders.verify` | `core.logging_setup`, `core.policy`, `.export`, `.install`, `.run`, `.scaffold`, `.smoke`, `.style` `:145` lazy (4, via `.scaffold`) | `builders.deliver` (7), + `tools/builders` (4) and `runtime_system` (5) after re-point | **L4** | 4 <= 4 <= 4 ✓ |

The five primitives are core-only leaves — the `autonomy.knobs` /
`browser.failures` / `agency.failures` shape — pinned at their true
dependency level (L1). `scaffold`/`verify` are the library API the
L4 tools surface and the L5 partner runtime consume: pinned at the
layer of their lowest importer (L4, `tools/builders`), the
`browser.provision` / `os.resources` shape (slices 112/114).
`verify`'s `max_imported` is 4 (via `.scaffold`), so given
`scaffold` at L4, `verify` is forced to exactly L4 — the chain is
tight, not a free choice.

Not pinned (stays L7, the entry-point half):

| Module | Why it stays L7 |
|---|---|
| `builders` (package `__init__`) | The L7 re-export surface; its only remaining static importer after the re-points is `cmdline.commands.builders:41` (L7). |
| `builders.deliver` | Imports `core` + the L1 siblings + **`backup.protect` (L5)** at `:159` — `max_imported` 5, so it cannot pin below L5; and it is the ship-it entry point (`zip_project` / `deliver_project` / `build_zip_and_deliver`). No static importers. |
| `builders.app_builder` | Already pinned L5 (T1.6); untouched. Imports `core` + `storage.kv` (L2); importers `runtime_media` (L5), `tools/build_app` (L7). |

Note the `deliver.py:159` import is what kills the "pin the
package" alternative concretely (see below): a package pin below L5
would make `deliver` itself violate, and a package pin at L5 would
still leave `tools/builders` (L4 → L5) violating.

### Why L4, not L1, for scaffold/verify (alternative considered)

Both modules *could* satisfy the pin rule at L1 (their own imports
bottom out at L1 once the siblings are pinned). L1 was rejected:
`scaffold`/`verify` are the template pipeline — `verify`
orchestrates the whole lifecycle (scaffold → install → tests →
serve+smoke → export) — not kernel leaves. Pinning them L1 would
let any layer import the full build lifecycle; L4 keeps the
lifecycle API at the layer of the tool surface that consumes it.
This is the same judgement the repo already makes for
`browser.provision` (max_imported 1, pinned L3) and `os.resources`
(max_imported 1, pinned L5).

### The slice-114 rejections, re-verified

- **Inject?** Rejected for both, verified. `tools/builders.register()`
  is invoked by the tools registry by dotted name
  (`tools/registry.py:3629` lists `"builders"` as a string; the
  registry is an audited dynamic loader). `_control_build()` is
  invoked by the chat dispatcher at `runtime.py:15539` (L5).
  Neither surface has an L7 caller in its path to inject from.
  Threading four callables through the registry / the chat
  dispatcher would churn the registry's calling convention for one
  tool and one chat command.
- **Pin the importers?** Rejected. `runtime_system`'s static
  importers are `agents/partner/runtime.py` (L5) at `:57` and `:105`
  — pinning it to L7 would create 2 new L5 → L7 violations.
  `tools/builders` has **zero** static importers (correction to
  slice 114, which said its "static importers are the L4 registry
  path" — the registry loads it by dotted name, dynamically, so no
  static importer exists). Pinning it to L7 would therefore create
  no new *static* violation, but it is still rejected: it would
  relabel an L4 tool surface as an entry-point module to excuse one
  import — layer-map gaming of exactly the shape slices 111/114
  rejected for `os.kernel` — and the real caller, the L4 registry,
  would still be loading an L7 module by name. The honest fix is
  the split, not relabelling the tool.
- **Pin the package `nomorals.builders` down?** Rejected, verified.
  The package holds the L7 lifecycle (`__init__` re-export surface,
  `deliver`). `deliver` imports `backup.protect` (L5), so a package
  pin below L5 would make `deliver` violate on its own imports;
  a package pin at L5 would resolve only `runtime_system` and still
  leave `tools/builders` (L4 → L5) violating. Only the library half
  is pinnable — which is the split above.

### Simulation (before editing)

`simulate.py` (scratch): the 7 pins injected into the test's own
`MODULE_PINS` in memory, full `scan_layering()` run, pin rule
checked per module with post-re-point importers, re-pointed lines
checked.

- Stage A (pins only, files untouched): **57 violations, identical
  set** — 0 removed, 0 added. The pins alone change nothing; the
  re-points do the removing.
- Stage B (pin rule): all 7 pins satisfy
  `max_imported <= L <= min_importer` (table above).
- Stage C (re-pointed lines): `tools/builders` (L4) → `scaffold`
  (L4) / `verify` (L4) same-layer; `runtime_system` (L5) →
  `scaffold` (L4) / `verify` (L4) downward. Package importers left
  after the re-point: only `cmdline.commands.builders` (L7).
- Predicted: **57 → 55**, exactly the 2 builders lines removed,
  0 added.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 7 new pins + evidence comments (`builders.export/install/run/smoke/style` → 1, `builders.scaffold/verify` → 4); `builders` LAYERS comment corrected ("the whole subtree sits at L7" → entry-point-vs-library split note); new `test_builders_library_split` (1 test, passes — see below). |
| `nomorals/tools/builders.py` | Import re-pointed: `from ..builders import ...` → `from ..builders.scaffold import KINDS, describe, scaffold` + `from ..builders.verify import build_and_verify`, with a do-not-"fix"-back comment. |
| `nomorals/agents/partner/runtime_system.py` | Same re-point (`...builders.scaffold` / `...builders.verify`) inside `_control_build()`, with a do-not-"fix"-back comment. |
| `nomorals/builders/__init__.py` | Docstring only: entry-point-vs-library note (the library half is pinned below L7; lower layers import the submodules directly). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 123 → 130 (both mentions). |
| `docs/CAPS_SWEEP_SLICE115.md` | This doc. |

No shim, no duplication, no file moved, no behaviour change. The
package `__init__` re-export surface is untouched, so
`from nomorals.builders import ...` keeps working for every existing
importer (the L7 CLI, `cmdline.commands.builders` / `.benchmark`,
`builders.deliver` internals). `MODULE_PINS` goes 123 → 130 entries;
`KNOWN_VIOLATIONS` stays 21 pairs; `KNOWN_DYNAMIC_IMPORTS`
untouched.

Stale claims checked, not changed: `builders/deliver.py:156-158`
(`backup is L5, builders is L7 — importing it from here would be an
upward import`) describes why `_split_archive` lives in
`backup.protect` (from backup's perspective — a *backup* import of
it from builders would be upward); it does not describe `builders`
as a single L7 layer, so it is left alone. No other `builders/`
docstring makes a layer claim (verified by grep for `L7` across
`nomorals/builders/`).

### The new test — and the one bug it caught

`TestLayering.test_builders_library_split` asserts the split
contract: the 7 pin values, the package/`deliver` still L7,
`app_builder` still L5, the four names identical objects via the
package vs the submodules, and (by AST over the two importer files)
that neither former package importer imports the bare package.

Its first draft failed — a real probe lesson, not a code issue:
`import nomorals.builders.scaffold as scaffold_mod` binds the
*function*, because the package `__init__` re-exports `scaffold`
the function, shadowing the `scaffold` submodule attribute on the
package object. The test now uses
`importlib.import_module("nomorals.builders.scaffold")`, which
returns the real module from `sys.modules`. The same shadowing is
why the standalone identity probe in this slice also uses
`importlib` for the submodule side. (The production re-points use
`from ..builders.scaffold import ...`, which resolves through the
import system, not the package attribute — unaffected.)

## Before / after

### `tests/test_layering.py` (8 tests → 9 tests)

| test | before (base `9324a52e`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 57 violations | FAIL — **55 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_builders_library_split` | — (new) | **PASS** |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 7 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 2
deleted builders lines — `tools/builders.py:41`,
`agents/partner/runtime_system.py:6369` — and nothing else. No new
pair appears. `test_no_upward_imports` still fails — the remaining
55 are class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 221 tests → 222)

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | **218 / 3 / 1 — identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

(The +1 passed is the new `test_builders_library_split`.
`test_16_layering_green` in `test_fix17_weaknesses.py` runs
`tests/test_layering.py` as a subprocess and expects it green; it
still fails while the 55 class-(b) violations remain, as before.
Counts derived from the progress dots — this pytest setup prints no
counts summary line when redirected, as in slice 114.)

### Own test files of the touched modules (8 files, junitxml)

`test_builders.py`, `test_builders_f2.py`,
`test_builders_godtier.py`, `test_builders_sweep.py`,
`test_builders_verify_wiring.py`,
`test_builders_app_builder_failures.py`, `test_chat_jobs.py`,
`test_partner_runtime.py` — the builders library suite plus the
partner-runtime/chat suites that cover the two re-pointed surfaces.

| | before | after |
|---|---|---|
| collected | 197 | 197 |
| passed / failed / skipped | **197 / 0 / 0** | **197 / 0 / 0 — identical** |

(A plain `-q` dot-count of the before-run looked like 1 failure +
8 skips; that was pollution from `selfheal` thread-exception
tracebacks printed into the progress area. The junitxml rerun is
the trustworthy number: 197 tests, 0 failures, 0 errors, 0 skipped,
exit 0 — before and after.)

### Probes (worktree copy verified on every probe)

- Identity: `KINDS` / `describe` / `scaffold` /
  `build_and_verify` are the same objects via the package and via
  the submodules (`is` checks, all True).
- `tools/builders.register()` on a fake registry, then the
  `build_project` tool: `action="kinds"` →
  `{'kinds': ['webapp', 'bot', 'cli_tool', 'rest_api', 'telegram_bot', 'dashboard']}`;
  `action="describe", kind="webapp"` → `kind='webapp'` — the `:41`
  leg still runs through the re-pointed import.
- `runtime_system` imports cleanly; `_control_build` source
  references `builders.scaffold` / `builders.verify` and no longer
  the bare package import — the `:6369` leg's import resolves.
- A real scaffold through the re-pointed path (`scaffold("webapp",
  "probeapp", tmpdir)`) → a `ScaffoldResult` with the 6 template
  files (`README.md`, `run.py`, `tests/test_app.py`, …).
- Pin values via the test's own `layer_of_dotted`: export/install/
  run/smoke/style 1, scaffold/verify 4, package 7, deliver 7,
  app_builder 5. `MODULE_PINS`: 130.
- Full probe script: `~/workspace/cap-sweep-scratch/s115/probes.py`
  (one probe correction, not a code issue: the first draft asserted
  `"from ...builders import" not in src`, which trips on the
  do-not-"fix"-back comment itself; the probe now checks the import
  *lines*).

### Ruff on touched files

- Before: **29 errors** across the 12 touched files (all
  pre-existing).
- After: **29 errors, identical set** — the only diff is the
  error-context snippet lines shifting in
  `runtime_system.py` (the added comment lines above the imports).
  `ruff format --check` was not run (pre-existing style drift,
  as in slice 114).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s115/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s115/tmp`.

- Exit code: **0**, single attempt, ~253 s (~4 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 90.5GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–114.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s115/doctor.log`.

## Leftovers

### Remaining violations: 55 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L6/L7-target group is now 6/6 closed. The 55
class-(b) redesigns are spelled out in the slice-109 doc
(`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are for later
slices — none was touched here. Next: the L4 → L5 bulk (50).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 55 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the builders split — left for a census slice. (This slice's 1
  new test widens the gap by 1, as slice 112's 1 new test did by 1
  and slice 114's 2 new tests did by 2.)

## Files changed

- `tests/test_layering.py` — 7 new pins + comments; `builders`
  LAYERS comment; new `test_builders_library_split`.
- `nomorals/tools/builders.py` — import re-pointed to the library
  submodules.
- `nomorals/agents/partner/runtime_system.py` — import re-pointed
  to the library submodules.
- `nomorals/builders/__init__.py` — docstring note on the split.
- `ARCHITECTURE.md` — `MODULE_PINS` count 123 → 130 (both mentions).
- `docs/CAPS_SWEEP_SLICE115.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s115/` —
  `upward_violations_before.txt` (57, base),
  `upward_violations_after.txt` (55),
  `neighbours_before.txt` (221: 217/3/1),
  `neighbours_after.txt` (222: 218/3/1),
  `owntests_before.xml` / `owntests_after.xml` (197, 0 failures each),
  `layering_after.txt`, `diagnose.py` / `diagnose.txt` (chain table),
  `pin_check.py` (static-importer scans + rejection evidence),
  `simulate.py` (pre-edit full-scan simulation: 57 → 55, exactly
  the 2 builders lines removed, 0 added), `dump_violations.py`,
  `probes.py` / `probes_out.txt`, `ruff_before.txt` / `ruff_after.txt`,
  `doctor.log`, `nm_home/` (fresh doctor home).
