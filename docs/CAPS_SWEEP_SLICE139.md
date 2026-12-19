# Caps sweep — slice 139: the cognition tick registry (5 violations, 81 → 0)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–138
worked them down to **5**, all class (b), all in one file. This slice
resolves the last group — the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items — by the redesign slices 109/113 prescribed: the L5
organs push into the L3 surface through a tick registry at boot,
instead of the surface pulling them in with lazy imports. The
violation count drops 5 → **0**, and `test_no_upward_imports` passes
for the first time since slice 103 unmasked the debt (81 → 0).

This is a production-code dependency inversion, not a pin: **no
`MODULE_PINS` entry was added or changed, `ARCHITECTURE.md` is
untouched, and `KNOWN_VIOLATIONS` stays 21 pairs**. The five ticks
still run — the wiring moved, the behaviour did not. `test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s139`, base `9f0e508b` (slice
138 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s139/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s139/upward_violations_before.txt`):
   **5 unique lines** — exactly the 5 slice 113 listed, line numbers
   unchanged since slice 113.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`, `diagnose_rest.txt`):
   for each module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). The
   importer table was checked FIRST (slice-130 warning; slice-135
   package-vs-module lesson). Every leg of the decision below was
   checked against that table.
3. Simulated all candidate fixes against the FULL violation list
   before editing (`simulate_all.py`, `simulate_all_out.txt` — one
   AST-level simulation of the redesign plus four in-memory pin
   scenarios, each applied and reverted).
4. Implemented the redesign, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched modules' own test files.

## The 5 lines

| # | Source (file:line at base) | Target | Imported name |
|---|---------------------------|--------|---------------|
| 1 | `cognition/surfaces.py:178` | `nomorals.agents.upgrade_queue` | `UpgradeQueue` |
| 2 | `cognition/surfaces.py:428` | `nomorals.autonomy.weakness` | `weakness_approve` |
| 3 | `cognition/surfaces.py:477` | `nomorals.missions.golden` | `run_golden_suite` |
| 4 | `cognition/surfaces.py:484` | `nomorals.missions.golden` | `mission_health_tick` |
| 5 | `cognition/surfaces.py:491` | `nomorals.agents.improvement` | `braineval_feed_tick` |

The imports are lazy, inside two functions: `:178` in `_hand_off_fix`
(the upgrade-queue ticket for an approved failure-loop fix), and
`:428`/`:477`/`:484`/`:491` in `cognition_action`'s action branches
(`weakness_approve`, `golden_run`, `mission_health`,
`braineval_feed`). All five are load-bearing: the failure-loop
approve handoff, the weakness-approve seam, the golden-run and
mission-health ticks, and the braineval feed tick — the actions
`cognition_action` exists to surface.

## Decision, with evidence

### The design — tick registry at boot + per-call injection

The slice-113 constraints were all re-verified at base (diagnose
tables):

- Every target has `max_imported` 5 on its own imports
  (`upgrade_queue`: agents siblings; `weakness`: `agents.autonomy_ledger`
  + `agents.upgrade_queue`; `golden`: `.mission`/`.progress` +
  `autonomy.weakness`; `improvement`: agents siblings +
  `cognition.surfaces`) — un-pinnable down, confirmed by simulation D
  (5 → 27).
- `cognition.surfaces` has `max_imported` 5 (these very lines), so
  L4 fails the pin rule; pinning it to L5 would create new violations
  — its static importers include `cognition.failure_loop` (L3,
  `:496,530`) and `tools.representation` (L4, `:179`) — confirmed by
  simulation B (5 → 3, +3) and C (5 → 7, +7).
- There is a second L3 caller, `failure_loop.py:530-531` (autonomous
  mode hands each applied fix to the upgrade queue), with NO L5
  caller to inject from.
- There is no L5 caller in the brain-tool path (`surfaces.register`
  itself, reached from `tools/representation` L4) to inject from —
  and the scheduler's golden/health/braineval jobs reach the same
  path by tool payload (`{"tool": "cognition", "args": {"action":
  "golden_run"}}`, `ensure_golden_job` / `ensure_mission_health_job`
  / `ensure_braineval_job`), so they have no L5 caller either.
- No lower-layer home exists for any consumed name (tree-wide grep,
  slice 113; re-confirmed: each name is defined once, in its L5
  organ).

So a plain injection at the call site does NOT work for every leg —
the fix is the slice-109 redesign, in two complementary halves:

**Half 1 — the registry (serves the L3 callers).**
`surfaces.py` exposes a module-level tick registry, stdlib-only (a
dict, no `nomorals` imports):
`register_cognition_tick(name, fn)` / `unregister_cognition_tick(name)`
/ `cognition_tick(name)` / `registered_cognition_ticks()`, over the five
names in `COGNITION_TICK_NAMES` (`upgrade_queue`, `weakness_approve`,
`golden_run`, `mission_health`, `braineval_feed`). `register` validates
(unknown name → `ValueError`, non-callable → `TypeError`) and returns
the previous provider so callers can restore it. `_hand_off_fix` and
`cognition_action` resolve each tick through `_resolve_tick(name,
ticks)`: per-call `ticks` override wins, the registry is the fallback.
The registry stores the callables as-is — `UpgradeQueue` the class
(called as `fn(context)`), the other four the organ tick functions
with their existing signatures — so no call logic changed, only the
lookup.

**Half 2 — per-call injection (serves the L5/L7 callers).**
`cognition_action(..., ticks=None)` takes the slice-112 `frame=`
shape. The two direct callers inject:
- `agents/partner/runtime_cognition.py` (L5): `_control_cognition`
  passes `ticks=_cognition_ticks_for(verb)` — the helper imports only
  the tick its verb needs, best-effort (a failed import leaves that
  tick unwired and the engine says so honestly). This covers BOTH
  runtime construction sites (bot + voice call) with no boot
  dependency — `nm voice` serves `/cognition` through the same
  runtime, and it never runs `run_chat_bot.py`. The runtime already
  imports `missions.golden` (`:337`, the job registrars) and
  `agents.improvement` (`:346`, the braineval job) — the injection
  follows imports it already owns.
- `cmdline/commands/cognition.py` (L7): `_cmd_cognition` passes
  `ticks=_cognition_ticks_for(action)` — the twin helper, same
  best-effort shape. The CLI is a separate process, so it wires its
  own ticks instead of relying on the bot's boot.

**Boot wiring (serves the paths with no caller to inject from).**
`scripts/run_chat_bot.py` registers all five real organs into the
registry right after the slice-114 `cli_commands` block, fail-open
per tick (one failed import unwires only that tick, never the boot).
This wires the brain-tool `cognition` closure and the failure
loop's autonomous handoff, which both run inside the bot process.

**Honest degradation (the rate-limit silence rule).** A tick that is
wired nowhere is never faked and never silently dropped:
- `cognition_action`'s tick branches return `ok False` with
  `"cognition tick '<name>' is not wired — the <organ> organ
  registers it at boot; no <thing> was run"` — no fabricated suite,
  health, or feed data.
- `_hand_off_fix` returns `{"handed_off": False, "reason": "upgrade-
  queue tick not wired — ...; approval recorded on the KB only"}` —
  never a fabricated ticket.
- The failure loop's autonomous handoff used to discard
  `_hand_off_fix`'s result entirely — a dropped handoff was
  invisible. It now records a `failure-loop handoff failed: ...`
  note on the KB next to the approval note when the handoff fails
  (a handed-off fix needs no note — the upgrade ticket itself is
  the record). The note is deduplicated by the KB, so a repeatedly
  unwired loop does not spam.

### Per-leg wiring (who wires what)

| Leg | Production path(s) | Wired by |
|-----|-------------------|----------|
| `:178` upgrade queue via `_hand_off_fix` | chat `proposal_approve` → `approve_proposal` | runtime injects `UpgradeQueue` per call; registry fallback |
| `:178` via `failure_loop.py:530` autonomous | scheduler failure-loop job in the bot process | boot registry; failure recorded on the KB when unwired |
| `:178` via brain-tool `cognition` closure | tools registry → `surfaces.register` | boot registry |
| `:428` weakness_approve | chat `/cognition weakness approve`, CLI | runtime / CLI inject per call; registry fallback |
| `:477` golden_run | chat, CLI, scheduler golden job payload | runtime / CLI inject per call; boot registry for the job path |
| `:484` mission_health | chat, CLI, scheduler health job payload | same as `:477` |
| `:491` braineval_feed | chat, CLI, scheduler braineval job payload | same as `:477` |

## What was NOT done (tested, rejected)

All simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt`). Scenario A is the
AST-level redesign (the 5 imports stripped from `surfaces.py`, the
L5→L5 / L7→L5 imports the two direct callers gain appended —
position-insensitive for the scan, and the conservative maximal
form since the real edit imports lazily, only the tick the verb
needs). Scenarios B–E are in-memory pin simulations (s138 shape).

| Simulation | Result |
|---|---|
| A. Redesign (registry + injection) | 5 → **0**: 5 removed, **0 added** ✓ — accepted. |
| B. Pin `cognition.surfaces` → L5 | 5 → **3**: 5 removed, **3 added** — FAILS MECHANICALLY (`failure_loop.py:496,530` L3→L5, `tools/representation.py:179` L4→L5), and role-wrong (the L3 inspection surface is not an L5 organ). |
| C. Pin `cognition.surfaces` → L4 | 5 → **7**: 5 removed, **7 added** — FAILS MECHANICALLY (the 5 lines persist at L4, plus 2 new from `failure_loop`). |
| D. Pin all four targets → L4 | 5 → **27**: 5 removed, **27 added** — FAILS MECHANICALLY (each organ strands its L5 legs: `upgrade_queue` 10, `improvement` 6, `weakness` 3, `golden` 2, plus the 5 lines re-appearing at L4). |
| E. Cascade: surfaces → L5 + failure_loop → L5 + tools/representation → L5 | 5 → **0**: 5 removed, 0 added — NUMERICALLY CLEAN but REJECTED ON ROLE (the slice-111 cascade-pin rejection). `failure_loop` is genuinely L3 by content (imports `scheduler.ensure` L2 + cognition siblings L3 only, `max_imported` 3) and `tools/representation` is genuinely L4 (the tools registrar, `max_imported` 3, importers L5-only); re-labelling the whole cognition package L5 to excuse the imports is layer-map gaming, not adjudication. The registry states true facts about the wiring instead. |
| F. Plain per-call injection, NO registry | Layering-identical to A (5 → 0) — REJECTED ON BEHAVIOUR, not by the scan: the failure-loop autonomous leg and the scheduler / brain-tool legs have no L5/L7 caller to inject from, so they would go unwired (honest "not wired", but a live-tick regression vs today in the bot process). The registry is what keeps those legs live. |

- **Move the tick functions down.** Rejected as a package move
  (slice 113, re-verified): each tick is built on its L5 organ
  (`UpgradeQueue` 716 lines over the agent evolution/notifier stack;
  `weakness_approve` in a 1,093-line organ; `run_golden_suite` /
  `mission_health_tick` in a 1,035-line organ that itself imports
  `cognition.surfaces`; `braineval_feed_tick` in an 886-line organ).
- **Re-point at a lower-layer home.** No lower-layer home exists for
  any name (each defined once, in its organ).
- **Move the dispatch up** (slice-113 option 2: the five action
  branches leave `cognition_action` for the L5 runtime/CLI caller).
  Rejected: it changes the chat/CLI action lists, splits
  `COGNITION_ACTIONS`, and still leaves the failure-loop leg with
  nowhere to go — the registry serves all five call paths with one
  seam instead.
- **Pin any other module.** No pin was changed; the 6 frozen dynamic
  imports are untouched.

## What changed

| File | Change |
|---|---|
| `nomorals/cognition/surfaces.py` | The tick registry (`COGNITION_TICK_NAMES`, `register` / `unregister` / `cognition_tick` / `registered_cognition_ticks`, `_resolve_tick`, `_not_wired`); the 5 lazy L5 imports removed; `_hand_off_fix(..., upgrade_queue=None)`, `approve_proposal(..., upgrade_queue=None)`, `cognition_action(..., ticks=None)`; docstring records the wiring. `__all__` gains the registry API. |
| `nomorals/cognition/failure_loop.py` | Autonomous handoff captures the result; a failed handoff is recorded on the KB (`failure-loop handoff failed: ...`). |
| `nomorals/cognition/__init__.py` | `register_cognition_tick` re-exported. |
| `nomorals/agents/partner/runtime_cognition.py` | `_cognition_ticks_for(verb)` helper + `_control_cognition` passes `ticks=` (slice-112 shape). |
| `nomorals/cmdline/commands/cognition.py` | `_cognition_ticks_for(action)` helper + `_cmd_cognition` passes `ticks=`. |
| `scripts/run_chat_bot.py` | Boot registers all five real organs (fail-open per tick) after the `cli_commands` block. |
| `tests/test_layering.py` | New `test_cognition_surface_ticks_registered_not_imported` (1 test, passes — see below). |
| `tests/test_cognition_surfaces_round.py` | `_clean_ticks` registry-isolation fixture; `test_proposal_approve_flow` wires the real `UpgradeQueue` (the new contract); 5 new tests (see below). |
| `docs/CAPS_SWEEP_SLICE139.md` | This doc. |

No pin, no shim, no duplication, no helper copied (the two
`_cognition_ticks_for` helpers are per-surface twins, each importing
only what its caller needs, cross-referenced in comments — the same
shape as the per-surface `frame_panel` passing from slice 112).
`MODULE_PINS` unchanged; `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No stale layer comment needed
fixing: `surfaces.py` claimed no layer, and the new docstring
paragraph states the wiring.

### The new tests

`TestLayering.test_cognition_surface_ticks_registered_not_imported`
asserts the redesign contract: `cognition.surfaces` is L3, it
statically imports none of the four organs, the five tick names are
exactly `COGNITION_TICK_NAMES`, a fresh process has an empty
registry, the boot script registers all five names, and the runtime
and the CLI both inject per call.

`tests/test_cognition_surfaces_round.py` (5 new tests, all pass):
- `test_cognition_tick_registry_validation` — unknown name →
  `ValueError`, non-callable → `TypeError`, register returns the
  previous provider, unregister round-trips.
- `test_cognition_ticks_registered_and_unwired` — unwired: all four
  tick actions return `ok False` with "not wired" and no fabricated
  data, and `_hand_off_fix` reports `handed_off False`; registered:
  stub ticks run and their results flow through (including a real
  proposal approve handing off to a stub queue with ticket
  `stub-ticket-1`); per-call `ticks=` beats the registry.
- `test_runtime_cognition_injects_ticks` — the L5 runtime passes the
  organs in: monkeypatched organ functions are reached through
  `_control_cognition` for all five verbs (weakness approve,
  golden_run, mission_health, braineval_feed, proposals approve 1).
- `test_cli_cognition_injects_ticks` — `nm cognition` passes the
  organs in: `golden_run` and `proposals --approve 1` through
  `_cmd_cognition` reach the monkeypatched organs, exit 0.
- `test_failure_loop_autonomous_handoff_unwired_is_noted` — the
  autonomous loop with an unwired registry still applies the fix
  and records the `failure-loop handoff failed: ... not wired ...`
  note on the KB.

**Fail-on-base, with one honest nuance.** The layering test FAILS
on a pristine base extraction at `9f0e508b`
(`~/workspace/cap-sweep-scratch/s139/base-wt`, via `git archive`):
`AssertionError` at the organ `assertNotIn`, and
`test_no_upward_imports` fails there with the 5 violations
(`newtest_base.txt`). The registry / unwired / autonomous tests
ERROR on base with `ImportError: cannot import name
'register_cognition_tick'` — the seam does not exist there
(`newtests_base.txt`). The two injection tests (runtime, CLI) PASS
on base as well as after: on base the lazy import resolves the
monkeypatched organ, so they do not discriminate base from after
— they guard the after-behaviour (the `ticks=` path), and the
layering test + the 0-violation dump are the evidence that no lazy
import remains to resolve them after.

## Before / after

### `tests/test_layering.py` (33 tests → 34 tests)

| test | before (base `9f0e508b`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 5 violations | **PASS — 0 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_cognition_surface_ticks_registered_not_imported` | — (new; FAILS on base) | **PASS** |
| other 31 tests | PASS | PASS |

Before: 31 passed / 2 failed (from the neighbour before-run).
After: **33 passed / 1 failed** (standalone after-run, ~384 s).
The violation diff (sorted lists, before vs after) is exactly the
5 deleted lines — no other line moved, no new pair appears.
**`test_no_upward_imports` passes — the first green since slice 103
unmasked the debt (81 → 0).**

### Neighbours (9 files, 246 tests → 247)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 246 | 247 (+1 new test) |
| passed / failed / skipped | 242 / 3 / 1 | **244 / 2 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | `test_dynamic_imports_are_frozen`, `test_16_layering_green` — **`test_no_upward_imports` is gone from the list** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 collected is the new test (passed). No new failure was
introduced — and no slots flake appeared in either run this slice.
One mode note, honestly reported: `test_16_layering_green` failed
with a `subprocess.TimeoutExpired` (300 s) in BOTH the before-run
and the after-run. That is NOT a regression from this slice: the
layering file already takes ~384 s after (and ~329 s at base per
slice 138), so the test's 300 s subprocess timeout is already blown
at base — proven by running `test_16` alone on the pristine base
extraction, where it ALSO times out (`test16_alone_base.txt`, 302 s),
and alone after, where it times out the same way
(`test16_alone_after.txt`, 302 s). Same test, same failing mode,
before and after. Note the file is now green except for the 6
dynamic imports — so once the timeout itself is addressed (a later
slice: longer timeout, or a faster layering file), `test_16` will
still fail on `test_dynamic_imports_are_frozen` alone until that
separate item is repaired.

### Own test files of the touched modules (1 file + boot tests)

`test_cognition_surfaces_round.py` (surfaces, failure loop,
runtime cognition, CLI cognition):

| | before | after |
|---|---|---|
| collected | 15 | 20 (+5 new tests) |
| passed / failed | **15 / 0** | **20 / 0 — identical, plus the 5 new** |

Boot tests for the touched boot script
(`test_scripts_run_chat_bot_failures.py`,
`test_run_chat_bot_shutdown.py` — before numbers measured in the
pristine base extraction):

| | before | after |
|---|---|---|
| collected | 42 | 42 |
| passed / failed | **42 / 0** | **42 / 0 — identical** |

### Probes (worktree copy verified on every probe)

- Boot-registration loop wires all five real organs; the registry
  holds the real functions/classes by identity (`registry
  ["golden_run"] is run_golden_suite`, etc.).
- `mission_health` through the registry (real organ, fresh home) →
  ok, "🩺 mission health: 0 reconciled, 0 stale-running, 0 failed".
- `weakness_approve` through the registry (real organ: weakness
  reported, then approved) → ok, real upgrade ticket
  `upg_01MA44B2W1CVJ2RNN7BVHPJDKS`.
- `proposal_approve` through the registry (real `UpgradeQueue`) →
  ok, handed off, real ticket
  `upg_01MA44B311R12EMDSFGPVRWJQD`.
- Unwired: `golden_run` → ok False, "cognition tick 'golden_run'
  is not wired — ...; no golden suite was run", no fabricated
  `regressed` data; `_hand_off_fix` → `handed_off False`,
  "upgrade-queue tick not wired — ...; approval recorded on the KB
  only".
- L5 runtime injects the real organs: `_control_cognition
  ("mission_health")` renders the real mission-health reply.
- L7 CLI injects the real organs: `_cmd_cognition
  ("mission_health")` exits 0.
- Failure-loop autonomous run through the wired registry applies
  the fix and leaves NO "handoff failed" note on the KB.
- Full probe script: `~/workspace/cap-sweep-scratch/s139/probes.py`
  (`probes.txt`).
- Not run live in the probe: a full real `run_golden_suite` (it
  runs every drill with no keys) and a full real
  `braineval_feed_tick` (it runs a live eval rung) — both are the
  real registered functions by identity, and their dispatch is
  proven by the stub tests; a full live run belongs on the user's
  box, not in a cell probe.

### Ruff on touched files

- Before (6 files, base): **18 errors** — `runtime_cognition.py`
  I001 ×4, `cmdline/commands/cognition.py` F401 ×1, `surfaces.py`
  F401 ×1 + I001 ×2, `run_chat_bot.py` SIM105 ×2 + I001 ×2,
  `test_cognition_surfaces_round.py` F401 ×1 + I001 ×5
  (`ruff_before.txt`).
- After (same 6 files + `test_layering.py` + `cognition/__init__.py`):
  **21 errors** — the same 6 files still **18, identical codes**
  (shifted line numbers only); `test_layering.py` contributes its 3
  pre-existing errors (SIM108 ×2 / SIM102 ×1, the same ones slices
  110–138 recorded); `cognition/__init__.py` and
  `failure_loop.py` are clean (0 errors). Four intermediate
  additions were fixed rather than kept (slice-112 style): three
  parenthesised imports in the new tests collapsed to the form
  ruff wants, and one blank line removed after the CLI's import
  block (ruff's isort wanted a single blank line before the
  section comment). `ruff format --check` fails on the touched
  files before and after (pre-existing style drift); not
  reformatted.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s139/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s139/tmp`.

- Exit code: **0**, single attempt, ~234 s (~3.9 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok).
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–138.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s139/doctor.log`.

## Leftovers

### Remaining violations: 0

`test_no_upward_imports` **passes**. The 81-violation debt slice
103 unmasked is closed. `test_dynamic_imports_are_frozen` still
fails with the identical 6 dynamic imports (a separate item,
untouched here).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
  It is now the only failure in `tests/test_layering.py`.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green, with a 300 s timeout. The file now takes ~384 s, so the
  timeout is blown at base (proven alone on the pristine base
  extraction, 302 s) — a later slice should address the timeout
  itself (longer timeout, or a faster layering file). Even with the
  timeout fixed, `test_16` will still fail on
  `test_dynamic_imports_are_frozen` until that item is repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of this slice — left for a census slice. (This slice's 6 new
  tests widen the gap by 6, as slices 112–138's tests did by 1–2
  each.)
- Live proof still owed on the user's box: a real `nm cognition
  golden_run` / `braineval_feed` end to end (the probe proves the
  wiring and the light legs live; the heavy legs are identity +
  stub proven here), and a real bot boot showing the five ticks
  registered (the doctor run does not start the bot).

## Files changed

- `nomorals/cognition/surfaces.py` — tick registry; 5 lazy L5
  imports removed; `ticks=` / `upgrade_queue=` seams.
- `nomorals/cognition/failure_loop.py` — autonomous handoff result
  recorded on the KB when it fails.
- `nomorals/cognition/__init__.py` — `register_cognition_tick`
  re-exported.
- `nomorals/agents/partner/runtime_cognition.py` — tick injection
  for `/cognition`.
- `nomorals/cmdline/commands/cognition.py` — tick injection for
  `nm cognition`.
- `scripts/run_chat_bot.py` — boot registers the five ticks.
- `tests/test_layering.py` — 1 new test.
- `tests/test_cognition_surfaces_round.py` — `_clean_ticks` fixture,
  updated approve-flow test, 5 new tests.
- `docs/CAPS_SWEEP_SLICE139.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s139/` —
  `upward_violations_before.txt` (5, base),
  `upward_violations_after.txt` (0),
  `neighbours_before.txt` / `neighbours_before.xml` (246: 242/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (247: 244/2/1),
  `layering_after.txt` / `layering_after.xml` (34: 33/1, ~384 s),
  `owntests_before.txt` / `owntests_before.xml` (15: 15/0),
  `owntests_after.txt` / `owntests_after.xml` (20: 20/0),
  `boottests_before.txt` / `boottests_before.xml` (42: 42/0,
  base worktree),
  `boottests_after.txt` / `boottests_after.xml` (42: 42/0),
  `test16_alone_after.txt` / `test16_alone_base.txt` (test_16 times
  out alone both after and on the pristine base — pre-existing
  blown timeout, mode identical),
  `diagnose.py` / `diagnose.txt` / `diagnose2.py` /
  `diagnose_rest.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit simulations:
  A redesign 5 -> 0, 0 added, accepted; B surfaces -> L5 5 -> 3,
  +3, mechanically rejected; C surfaces -> L4 5 -> 7, +7,
  mechanically rejected; D targets -> L4 5 -> 27, +27,
  mechanically rejected; E cascade 5 -> 0, numerically clean but
  role-rejected),
  `sim_E_check.txt` (scenario E re-run standalone, 5 -> 0),
  `dump_violations.py`, `probes.py` / `probes.txt`,
  `ruff_before.txt` / `ruff_after.txt` / `ruff_base/` (base blob
  for the CLI I001 check),
  `newtest.txt` (new layering test passes after),
  `newtest_base.txt` / `newtests_base.txt` (fail-on-base proof),
  `layering_before` counts via the neighbour before-run (33: 31/2),
  `doctor.log` (exit 0, single attempt, ~234 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base extraction at `9f0e508b`
  via `git archive`, used for the fail-on-base checks, the boot
  before-numbers, and the test_16 base-alone proof).
