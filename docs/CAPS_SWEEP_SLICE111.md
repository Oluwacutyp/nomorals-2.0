# Caps sweep — slice 111: resolve the L2 → L3 group (7 violations) by pin adjudication

## What this slice did

Slice 109 classified the 81 upward-import violations; slice 110
adjudicated the 3 class-(c) pin-rule contradictions, leaving **75**,
all class (b). This slice takes the smallest debt group — **L2 → L3,
7 violations** — and resolves **all 7**. No production code was
changed: every fix is a pin adjudication in `tests/test_layering.py`
(plus comment-only consequences in the `LAYERS` map and
`ARCHITECTURE.md`), decided per item on the slice-110 evidence
standard. The violation count drops 75 → **68**. No other debt group
was touched; `test_dynamic_imports_are_frozen` (6 dynamic imports)
is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s111`, base `33117bf0`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree copy
on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s111/tmp`.

## Method

1. Re-ran `tests/test_layering.py` at base and regenerated the
   violations list from the failure output
   (`~/workspace/cap-sweep-scratch/s111/upward_violations_before.txt`):
   **75 unique lines** (the raw grep gave 76 — the
   `runtime_meta.py:4457` line appears once in the assertion-diff
   header as well as in the violation list; deduped with `sort -u`).
   The L2 → L3 group is exactly the 7 slice 109 listed — confirmed,
   not trusted blindly.
2. For each of the 7, read the importing module, the import line, what
   the imported name is used for, and the target module's layer and
   full import list; then ran a tree-wide static-importer scan for
   every candidate pin (a script using the test's own
   `imported_nomorals` / `module_layer` / `layer_of_dotted`, saved as
   `~/workspace/cap-sweep-scratch/s111/pin_check.py`). A pin was
   accepted only if it satisfies the test's own rule —
   `max_imported <= L <= min_importer_layer` — for ALL of the
   module's imports and importers, and the full scan with the pins
   applied was run before editing to prove zero new violations.
3. Alternatives (move helper down / inject / re-point) were tested per
   item and rejected with evidence (see the per-item tables).

## The L2 → L3 group — per-item diagnosis and fix

All 7 imports are lazy (inside methods), all load-bearing, all
genuine uses — none is incidental or removable.

### Items 1–2 — `commitments/service.py:212,213` → `planning.commitment_sync` + `planning.graph`

| Fact | Evidence |
|---|---|
| Import lines | `sync_graph()`: `from ..planning.commitment_sync import sync_ledger_to_graph` (`:212`) and `from ..planning.graph import WorldGraph` (`:213`) |
| Use | Projects the ledger into the planning world graph (AA-12): `sync_ledger_to_graph(self._ledger, WorldGraph())`; called by `add` / `mark` / `extract`. The module docstring states the design: "the planning world graph is a projection of it". Best-effort (failure logged, never raised). |
| Targets' layers | `planning.commitment_sync` L3 (package), `planning.graph` L3 (package). Neither is a leaf: `commitment_sync` (510 lines) imports `.failures` (L3); `graph.py` (1,459 lines) imports core (L1) + `.failures` (L3) + lazy `storage.sidecars` (L2), `.estimates` (L3) and `memory.manager` (L3, `:1087`). `graph.py` cannot be pinned below L3 (`max_imported` 3 > 2). |
| Move down? | Rejected: moving `WorldGraph` out of `planning/` is a package move of the planning organ's core engine (imported by agents L5, cmdline L7, `planning/service` L3); moving `commitment_sync` without the graph is pointless — it projects *into* `WorldGraph`. Out of scope for this slice by the task's own rule. |
| Inject? | Rejected: `sync_graph` is called internally by `add`/`mark`/`extract`; injecting a graph factory would make the projection a no-op for every direct `CommitmentService` user that does not inject one — a behaviour change beyond the fix, not an inversion. |
| Re-point? | No lower-layer home exists for either name (`sync_ledger_to_graph` / `WorldGraph` live only in `planning/`). |
| Ruling | **Pin the importer: `nomorals.commitments.service` → L3.** The module is a service + chat surface composing an L3 engine by design, not data: its package comment ("data-only organ") describes the *ledger*, which stays L2. This is the slice-109-sanctioned redesign for this group ("lift these service modules to L3 (a pin — a layering decision)") and the exact shape of the finance precedent (agent-facing modules pinned L5, ledger-facing remainder stays L4). Pin-rule check: own imports are core L1, `.ledger` L2, `planning.*` L3, `household.service` L2 → `max_imported` 3; static importers are `tools/commitments_standalone` (L4, top-level), `agents/partner/runtime_reach` (L5), `cmdline/commands/commitments` (L7) → `min_importer` 4; 3 <= 3 <= 4 ✓. No L2 module imports the service — `reviews/jobs`, `focus/service`, `goals/providers`, `planning/service` all import `commitments.ledger`, not the service — so no new violation is created. Resolves both lines. |

### Items 3–6 — `decisions/service.py:217,221,232,236` → `planning.counterfactual` + `planning.graph`

| Fact | Evidence |
|---|---|
| Import lines | `whatif_block()` (`:217,221`) and `whatif()` (`:232,236`): `from ..planning.counterfactual import render_whatif_block, whatif_for_options` and `from ..planning.graph import WorldGraph` |
| Use | The what-if comparison: match each option to a world-graph node, simulate the change against the live graph, name the least-disruptive option. The simulation never writes. The module docstring states the design: "The what-if comparison runs through `planning.counterfactual` against the live world graph". |
| Target `counterfactual` | **A stdlib-only leaf.** 285 lines; its only imports are `logging`, `dataclasses`, `typing` — zero `nomorals` imports, verified by grep and by the test's own `imported_nomorals` (own imports: `[]`). The graph it simulates is a duck-typed `graph: Any` argument (`render_whatif_block` guards with `hasattr(graph, "get")`; `simulate_counterfactual` calls the graph's own `simulate_disruption`); it never imports `WorldGraph`. Its static importers are `decisions.service` (L2 at base), `planning.service` (L3, relative `from .counterfactual import`, `:200`) and `cmdline/commands/decisions` (L7). |
| Target `graph` | L3, genuinely the planning engine (see items 1–2: `max_imported` 3 via `memory.manager`; cannot be pinned below L3). |
| Ruling, counterfactual lines (`:217,232`) | **Pin the target: `nomorals.planning.counterfactual` → L2.** The wrong side is the target's package-implied L3 — the slice-110 `autonomy.knobs` ruling in the same shape (stdlib-only leaf living in a higher package; `scheduler.recurrence` is the other precedent). Pin rule: `max_imported` (0) <= 2 <= `min_importer` (2 at base — `decisions.service`; 3 once that service is pinned L3 in this same slice; either way L2 satisfies). Lowering a target can never create an upward violation for its importers. Resolves 2 lines on the target side. |
| Ruling, graph lines (`:221,236`) | **Pin the importer: `nomorals.decisions.service` → L3**, same reasoning as items 1–2. Own imports: core L1, `.journal`/`.rfc` L2, `planning.*` L3 → `max_imported` 3; static importers `tools/decisions_standalone` (L4, top-level), `runtime_reach` (L5), `cmdline/commands/decisions` (L7) → `min_importer` 4; 3 <= 3 <= 4 ✓. `focus/service` and `reviews/jobs` import `decisions.journal`, not the service. Resolves 2 lines. |
| Move down / inject, graph | Rejected for the same reasons as items 1–2 (package move; `whatif_block`/`whatif` construct `WorldGraph()` internally and are called by the chat handler, so injection without a default would change default behaviour). |
| Note | The service pin alone would have resolved all four lines; the counterfactual pin is an independently true correction, not belt-and-braces for the count — it states a fact about the module (zero imports) that holds regardless of the service pin, and it is a one-line revert if a later slice disagrees, without changing the count. |

### Item 7 — `preferences/service.py:284` → `cognition.representation`

| Fact | Evidence |
|---|---|
| Import line | `learn()`: `from ..cognition.representation import _ledger_for` (`:284`, lazy inside the `entries is None` branch) |
| Use | Reads the live representation ledger (`ledger.recent(limit=0)` when the ledger opts into unlimited, else `limit=1000`) and learns preference weights from entries carrying `metadata.domain` + feedback. `learn(entries=None)` — the no-arg form reads the live ledger; the injected-entries form already exists. |
| Target's layer | `cognition.representation` L3 (package). 913 lines; imports core (L1) + `storage.db` (L2) + lazy cognition siblings (`.ledger_ext`, `.action_registry`, L3) → `max_imported` 3, so it cannot be pinned below L3. Its other importers are all L5 (agents, connectors, runtime). Moving the representation ledger down out of `cognition/` is a package move — out of scope. |
| Inject? | Considered and rejected as the fix: the injection seam already exists (`learn(entries=...)`), and the two production no-arg callers (`cmdline/commands/prefs.py:82`, `tools/preferences_standalone.py:96`) could pass entries — but removing the live-ledger default would change documented behaviour ("Learn from representation-ledger entries (or the live ledger)") for every direct `PreferencesService().learn()` caller, including the test at `tests/test_preferences_standalone.py:151` which uses the injected form and the no-arg form the CLI/tool rely on. A behaviour change to keep a layer label is not a fix. |
| Ruling | **Pin the importer: `nomorals.preferences.service` → L3.** The module is "one surface over store + feedback + reader" whose `learn` verb is a core verb, not an incidental import; it genuinely operates at L3. Pin rule: own imports are intra-package L2 + `cognition.representation` L3 → `max_imported` 3; static importers are `tools/preferences_standalone` (L4, lazy) and `cmdline/commands/prefs` (L7) → `min_importer` 4; 3 <= 3 <= 4 ✓. The other preferences consumers (`music/ambiguous`, `search/federated`, `sync/producers`) import the reader/store, not the service. Resolves 1 line. |

### What was NOT done (tested, rejected)

- **Move `WorldGraph` / `commitment_sync` / `counterfactual` / `representation` down to L2 or `core`.** `counterfactual` needs no move (it is already import-free — the pin states that fact). The other three are package moves of planning/cognition organs, out of scope for this slice by the task's rule; each would drag its own importers with it (`graph.py` alone has 7 static importers across L2–L7 plus its lazy `memory.manager` leg).
- **Pin `planning.graph` L2.** Fails the pin rule on its own imports (`memory.manager` L3 lazy, `.failures`/`.estimates` L3) — `max_imported` 3 > 2. Not attempted.
- **Pin `cognition.representation` L2.** Fails the same way (`max_imported` 3 via its cognition siblings).
- **Cascade-pin `planning.failures` / `planning.config` lower to make `commitment_sync` pinnable.** `commitment_sync` imports `.failures` (L3), whose lazy `.config` is also L3; pinning the chain down to excuse one import is layer-map gaming, and `commitment_sync`'s role is explicitly a projection *into* `WorldGraph` — a planning-layer job by its own docstring.
- **Inject the engine into the three services.** Each service's L3 use is its designed default path (`sync_graph` inside `add`/`mark`/`extract`; `WorldGraph()` inside `whatif_block`/`whatif`; the live-ledger default of `learn()`); removing the default changes behaviour for direct users. The one place injection already exists (`learn(entries=...)`) was kept as-is.
- **Re-pin any other module.** No other pin was changed; the 68 remaining violations and the 6 frozen dynamic imports are untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | New pin `"nomorals.commitments.service": 3` + comment (resolves items 1–2). |
| `tests/test_layering.py` | New pin `"nomorals.decisions.service": 3` + comment (resolves items 5–6; items 3–4 also resolve via the counterfactual pin). |
| `tests/test_layering.py` | New pin `"nomorals.preferences.service": 3` + comment (resolves item 7). |
| `tests/test_layering.py` | New pin `"nomorals.planning.counterfactual": 2` + comment (resolves items 3–4 on the target side). |
| `tests/test_layering.py` | `LAYERS` comments for `commitments` / `decisions` / `preferences` updated to note the service module is pinned L3 (comment-only; the finance comment is the precedent). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 109 → 113 in both places. (Note: the line-34 figure still said 108 at base — slice 110 updated only the line-74 figure; both now read 113, verified against `len(MODULE_PINS)`.) |
| `docs/CAPS_SWEEP_SLICE111.md` | This doc. |

No production file was touched (`git status` shows only these three
files). No shim, no duplication, no behaviour change. `MODULE_PINS`
goes 109 → 113 entries; `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

## Before / after

### `tests/test_layering.py` (8 tests)

| test | before (base `33117bf0`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 75 violations | FAIL — **68 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| other 6 tests | PASS | PASS |

Before: 6 passed / 2 failed. After: 6 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 7
deleted L2 → L3 lines — no other line moved, no new pair appears,
and no L2 → L3 line remains. `test_no_upward_imports` still fails —
the remaining 68 are class-(b) debt, reported explicitly, not
claimed passing.

### Neighbours + own tests

Neighbour set (9 files: `test_layering.py`,
`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`,
`test_world_prosperity.py`, `test_slots_quickstart.py`,
`test_wager_integrity.py`, `test_finance_standalone.py` — 221 tests):

| | before | after |
|---|---|---|
| passed / failed / skipped | 217 / 3 / 1 | 217 / 3 / 1 — **identical failure names** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | same three, unchanged |

(`test_16_layering_green` in `test_fix17_weaknesses.py` runs
`tests/test_layering.py` as a subprocess and expects it green; it
still fails while the 68 class-(b) violations remain, as before.)

Own test files of the touched modules
(`test_caps_slice33.py`, `test_games_slice5.py`,
`test_planning_focus_standalone.py`, `test_commitment_graph_sync.py`,
`test_planning_commitment_sync_failures.py`, `test_preferences.py`,
`test_preferences_standalone.py`, `test_gapfix_counterfactual.py` —
187 tests):

| | before | after |
|---|---|---|
| passed / failed | 186 / 1 | 186 / 1 — **identical failure name** |
| failure | `test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged` | same test, unchanged |

That failure is pre-existing and unrelated to this slice: it asserts
`household_available()` is `False` on main (household layer
unmerged), but in this worktree the household service import
resolves, so it returns `True`. No production code was changed, so
no behaviour could have moved it; it fails identically before and
after.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.commitments.service` 3, `nomorals.decisions.service` 3,
`nomorals.preferences.service` 3,
`nomorals.planning.counterfactual` 2, `nomorals.planning.graph` 3,
`nomorals.cognition.representation` 3,
`nomorals.commitments.ledger` 2 (unchanged — the data stays L2),
`nomorals.tools.commitments_standalone` 4. `MODULE_PINS`: 113.

Behaviour probes (no production code changed, so these confirm the
pin-only change disturbed nothing — every seam still runs):
- `CommitmentService.add(...)` then `sync_graph()` → `1` (the
  commitment is projected into the world graph).
- `DecisionService.whatif_block` / `whatif` render the honest
  "no world-graph node matches this option" block on an empty graph
  (no nodes to match — the expected honest output, not an error);
  `whatif_for_options(WorldGraph(), ["Launch"])` direct returns
  `unmatched` with the same reason.
- `PreferencesService.learn([entry])` (injected entries) → `ok True`;
  `learn()` with no args (live-ledger default) → `ok True`,
  665 skipped — the lazy `cognition.representation` import path
  still runs.
- `PreferencesService.status()` → `ok True`.

### Ruff on touched files

- Before (base blob of `test_layering.py`): 3 errors (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slice 110 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s111/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s111/tmp`.

- Attempt 1: killed by SIGTERM at ~180 s (infra kill — the session
  reported `subprocess.sigterm`); only 7 log lines (startup phase,
  no health report yet). Saved as `doctor_attempt1.log`.
- Attempt 2 (retry, as tasked): ran detached via `nohup` and
  **completed in ~240 s** with a full health report, no tracebacks
  or errors. Its exit code was not captured directly (detached run);
  the complete report in `doctor.log` is the evidence it finished
  normally. Head lines: `NoMorals Core 0.1.0 profile=workstation`,
  database at the fresh home (`schema v0`, latest v96, 96 pending,
  read-only, 0 tables, integrity ok), `disk: 91.9GB free`, python
  3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109/110.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full logs: `~/workspace/cap-sweep-scratch/s111/doctor.log`
  (attempt 2) and `doctor_attempt1.log` (attempt 1).

## Leftovers

### Remaining violations: 68 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The L2 → L3 group is closed — zero lines remain.
The 68 class-(b) redesigns are spelled out in the slice-109 doc
(`docs/CAPS_SWEEP_SLICE109.md`, "Leftovers") and are for later
slices — none was touched here. Next smallest groups: L3 → L4 (4),
L3 → L5 (8).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 68 class-(b)
  violations are repaired.
- `test_commitments_household_honest_when_unmerged` fails in this
  worktree (household layer present here, test expects it unmerged)
  — pre-existing, environmental, unrelated to layering; needs the
  owner's call on whether the household merge landed.

## Files changed

- `tests/test_layering.py` — 4 new pins + comments; `LAYERS`
  comments for `commitments` / `decisions` / `preferences`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 109 → 113 (both mentions).
- `docs/CAPS_SWEEP_SLICE111.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s111/` —
  `upward_violations_before.txt` (75, base),
  `upward_violations_after.txt` (68), `layering_before.txt`,
  `layering_full_before.txt`, `layering_full_after.txt`,
  `neighbours_before.txt`, `neighbours_after.txt`,
  `owntests_before.txt`, `owntests_after.txt`, `pin_check.py`
  (pre-edit simulation of the 4 pins against the test's own scan),
  `probes.py`, `test_layering_base.py` (base blob for the ruff
  before-count), `doctor.log` (attempt 2), `doctor_attempt1.log`
  (attempt 1, SIGTERM-killed), `nm_home/` (fresh doctor home).
