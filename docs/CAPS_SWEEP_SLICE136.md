# Caps sweep — slice 136: the tools/offline singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–135
worked them down to **8**, all class (b). This slice resolves the
`tools/offline.py` subgroup — its single line, against the target
`nomorals.agents.offline_host` — by pinning the importer at L5 as a
genuine composition surface, in the T1.6 shape (slices 116–129,
131–135). The violation count drops 8 → **7**. Unlike slice 130's
packs line, this importer has NO L4 static importer at all — its
only static importer sits at L5 — so the pin rule holds cleanly
here; the slice-130 warning was checked first and does not bite. No
other debt group was touched (not the other 2 L4 → L5 singletons,
nor the 5 `cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s136`, base `ebea5be0` (slice
135 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s136/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s136/upward_violations_before.txt`):
   **8 unique lines**. The 1 offline line is at
   `tools/offline.py:24` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5
   offline host, with one static importer at L5 and none below —
   the T1.6 pin. The target-down chain was simulated the same way
   and rejected on mechanics (and role).
4. Simulated all five candidate fixes against the FULL violation
   list before editing (`simulate_all.py`,
   `simulate_all_out.txt` — one script, five scenarios, each
   applied in memory on `MODULE_PINS`/`LAYERS` and reverted).
5. Implemented the pin, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched modules' own test files.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/offline.py:24` | `nomorals.agents.offline_host` | `OfflineHost`, `summarize_offline_state` |

The import is at module top level (`:24`), alongside
`core.policy` (`:25`, L1) and the offline organ itself (`:26`,
L4). The target is the L5 offline host (`agents/offline_host.py`,
537 lines) — the store-and-forward host over the persisted FIFO
queue, not a small organ leaf — so the decision below checks
carefully what the imported names actually are and whether this
module composes that host or reaches for a helper that belongs
lower.

## Decision, with evidence

### The line (`:24`, the offline brain tool) — PIN THE IMPORTER L5

The `offline` tool is the offline-fallback brain tool — "A thin
surface over `nomorals.offline` and `nomorals.agents.offline_host`"
(its own docstring) — over the L5 offline host: status/queue
compose `summarize_offline_state` (queue rows, the 5-minute sync
job, the BrainGate episodes, the matrix), matrix composes
`matrix_table` from the offline organ, and sync composes
`OfflineHost.drain` — the same drain the 5-minute tick runs. That
is what the tool IS, not a mechanical reach.

### The importer — `tools/offline` pins L5

| Fact | Evidence |
|---|---|
| Role | The offline-fallback brain tool surface over the L5 offline host (see above). Same shape as `tools/health_standalone` (slice 133, a tool surface over an L5 organ) and `tools/models_provision` (slice 135): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | The `:24` offline_host leg (L5) + `core.policy` `:25` (L1) + the offline organ `:26` (L4). Nothing else. |
| Static importers (`min_importer` 5) | ONE, at L5: `agents/partner/runtime_hardware_mesh.py:436` (the /offline chat surface — a lazy import inside `_control_offline`). So 5 <= 5 <= 5 satisfies the pin rule. |
| Pin rule | 5 <= 5 <= 5 ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `offline_host`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, the host has no static importer below L5 (email_triage, partner runtime, tools/autonomy all L5; cmdline L7). |
| Slice-130 check | No L4 static importer exists: the registry loads the module dynamically by dotted name (`registry.py:3547 "offline"`), and the `nm offline` CLI (`cmdline/commands/offline.py:96`) imports the host directly, never the tool. The one apparent importer is the L5 chat surface, verified with the test's own `imported_nomorals` (the diagnose's importer list contains only it). The slice-130 failure mode does not bite. |

### The target organ — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `agents/offline_host` (L5) | 5 (offline organ L4, scheduler.ensure L2, `agents.email_triage` `:308` L5, core.failure_store L1) | 4 — this module, `:24` (the only one below L5; the others are `agents/email_triage` L5, `agents/partner/runtime` L5 ×2, `cmdline/commands/offline` L7, `tools/autonomy` L5) | **Stays L5: pinning it down is mechanically neutral at best and role-wrong** (8 → 8 at L4, scenario B — it strands its `:308` email_triage leg; the extended chain adds 2, 8 → 9, scenario C). It is the 537-line store-and-forward host (gateway/notifier/email-applier wiring, version map, conflict publish, the 5-minute tick registrar — its own docstring: "it lives in `agents/` (layer 5), not in `offline/`"), not L4 foundation. |
| `agents` (package, L5) | 5 (its own submodules) | none | Stays L5; the organ package. Re-layering the whole package at L4 gives 8 → 520, +515 (scenario E). |
| `agents/email_triage` (L5) | 5 (connectors L5 ×2) | 5 | Stays L5; the email triage the host's applier reaches. Pinning it down with the host adds 2 (scenario C). |
| `tools/registry` (L4) | 4 | 4 | Stays L4; the registry that loads the tool dynamically by dotted name. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Like slices 132–135, this slice is bounded by
MECHANICS as well as role: the chain-down scenarios fail on the
numbers (or net zero) as well as on role.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/offline`) | 8 → **7**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer below L5, and the pin also repairs offline_host's own pin rule. |
| B. Chain: the offline host → L4 (`agents/offline_host`) | 8 → **8**: 1 removed, **1 added** — NET ZERO (the `:308` agents.email_triage leg arrives), and role-wrong (the host is the L5 store-and-forward host by design, not L4 foundation). |
| C. Chain extended: offline_host → L4 + agents/email_triage → L4 | 8 → **9**: 1 removed, **2 added** — FAILS MECHANICALLY (email_triage strands its two connectors legs, `:500` and `:732`), and role-wrong. |
| D. Chain: importer → L5 + offline_host → L4 | 8 → **8**: 1 removed, **1 added** — NET ZERO (same as B; the offline_host leg of the pair is the same mis-statement). Redundant with A anyway. |
| E. Chain: the whole agents package → L4 (`MODULE_PINS` entry, longest-prefix) | 8 → **520**: 3 removed, **515 added** — FAILS MECHANICALLY (the whole agents organ re-layered), and role-wrong. It also touches the forbidden boot-wiring lines (cognition/surfaces `:178`/`:491` leave only because their targets re-layer) — another reason never to run it. |

- **Move the consumed piece down.** Rejected on analysis, not
  just role: the consumed names are NOT a small data/helper leaf
  like slice 130's tutorial chain. `summarize_offline_state`
  itself is a pure durable-state read and could in principle
  move — but the tool's `sync` action needs `OfflineHost.drain`
  (gateway/outbox pump, notifier conflict publish, version map),
  and both names ride the single `:24` statement, so moving the
  summary alone leaves the line. Moving the host means moving
  the 537-line L5 agents host itself, which is scenario B under
  another name.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  each consumed name is defined only in the L5 offline host
  (`OfflineHost` at `offline_host.py:71`,
  `summarize_offline_state` at `:394`). Re-pointing at
  `nomorals.offline` gives only the queue and the matrix, not the
  host or its drain — the sync action would have no host to drain
  through.
- **Inject the service via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `/offline` works for every registry caller (the registry
  loads it by dotted name with no per-caller wiring), and the
  /offline chat surface calls `offline_sync` directly — an
  injected host would move the import to the caller, not remove
  the composition.
- **Pin `tools/offline` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:24` leg — L5 is the only pin that
  covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 7 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.offline` → 5, after `nomorals.tools.models_provision`); new `test_tools_offline_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 151 → 152 (both mentions). |
| `docs/CAPS_SWEEP_SLICE136.md` | This doc. |

`MODULE_PINS` goes 151 → 152 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test. No stale layer comment
needed fixing in the production module: its docstring claims no
layer (it says "A thin surface over `nomorals.offline` and
`nomorals.agents.offline_host`"), and no comment in it describes
it as L4.

### The new test

`TestLayering.test_tools_offline_composition_pin`
asserts the pin contract: the pin values
(`tools/offline` 5, `tools` still 4,
`agents.offline_host` still 5, `agents` still 5,
`agents.partner.runtime_hardware_mesh` 5), the module still
statically imports `nomorals.agents.offline_host` (the pin
re-layers the composer, it does not remove the composition), the
`:24` leg still runs — on a tmp home (`Path.home` patched so the
default queue root lands there, never the real `~/.devon/offline`)
the tool answers status (empty queue, live connectivity honestly
unknown), matrix (rows with feature/level), queue (empty) and
sync (an empty drain applies nothing and reports ok), and an
unknown action fails honestly ("unknown offline action") — and
the registry seam still attaches the tool and answers through it
(the same drive as
`tests/test_hardware_mesh_standalone.py`'s
`test_offline_tool_status_matrix_queue`), and the tool's only
production static importer is exactly
`agents.partner.runtime_hardware_mesh` (computed with the test's
own scan functions over `iter_modules`, not assumed — with the
note that the `nm offline` CLI imports the host directly, never
the tool), while the registry still loads it dynamically by
dotted name (`registry.py:3547 "offline"`, with the census
comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `ebea5be0`
  (`~/workspace/cap-sweep-scratch/s136/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`).

## Before / after

### `tests/test_layering.py` (30 tests → 31 tests)

| test | before (base `ebea5be0`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 8 violations | FAIL — **7 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_offline_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 28 tests | PASS | PASS |

Before: 28 passed / 2 failed. After: 29 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted offline line —
`tools/offline.py:24 (L4) imports nomorals.agents.offline_host (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 7 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 243 tests → 244)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 243 | 244 (+1 new test) |
| passed / failed / skipped | 239 / 3 / 1 | **239 / 4 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | the same 3, **plus the slots flake below** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 collected is the new test (passed). The extra failure is
the known slots flake, not a regression:
`test_slots_quickstart.py::SlotsQuickstartGroupTests::test_group_quickstart_moves_estate_money_exactly`
failed in the after-run only — credit 600 not in
(0, 200, 400, 1000, 2000, 20000), a randomness-dependent payout
assertion. It **passes alone** in the after-worktree
(`slots_flake_alone_after.txt`, exit 0) and **passes alone** on
the pristine base worktree (`slots_flake_alone_base.txt`, exit
0) — the same shape as slices 116 and 120, where it failed in a
before-run and passed alone at base. This slice's change (one
layering pin + one test + a doc count) cannot affect slots
payouts. No new failure was introduced.

### Own test files of the touched modules (2 files)

`test_hardware_mesh_standalone.py` (the offline tool: status /
matrix / queue) and `test_gapfix_offline_host.py` (the offline
host: queue/drain/tick/applier).

| | before | after |
|---|---|---|
| collected | 40 | 40 |
| passed / failed / skipped | **39 / 1 / 0** | **39 / 1 / 0 — identical** |
| failure | `test_ensure_offline_sync_job_registers` | **identical name** |

The single failure is pre-existing at base, proven the slice-122
way: it fails alone at base (`owntest_flake_alone.txt`) — the
second `ensure_offline_sync_job` call returns a *different* dict
(`already_scheduled: True`) instead of the identical object the
test asserts (`is job`), an identity assertion on the scheduler's
re-registration path, unrelated to layering. The pin changes no
behaviour — the same tool, the same host — and the identical
39/1/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.offline` 5, `nomorals.tools` 4,
`nomorals.agents.offline_host` 5, `nomorals.agents` 5,
`nomorals.agents.partner.runtime_hardware_mesh` 5.
`MODULE_PINS`: 152. Violations: 7.
Full probe: `~/workspace/cap-sweep-scratch/s136/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–135
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +37 from the pin comment, SIM102 +158 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s136/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s136/tmp`.

- Exit code: **0**, single attempt, ~224 s (~3.7 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 84.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–135.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s136/doctor.log`.

## Leftovers

### Remaining violations: 7 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/offline` subgroup is 1/1
closed. The remaining 2 L4 → L5 lines are both singletons (from
the after-list, measured — matches slice 135's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 2 singletons | 1 each | `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: either singleton, one decision each — the same
per-line shape as this slice. Note for the next slice: this
slice's chain was bounded by MECHANICS as well as role, but in a
new shape — the single-target chain was not a blow-up but a NET
ZERO (8 → 8, scenario B: the host strands exactly one L5 leg,
its email-triage import), the extended chain still fails (8 → 9,
scenario C), and the whole-organ chain gives 8 → 520, +515
(scenario E) — like slices 132–135, unlike slices 116–131,
where the chain was mechanically clean and only role-rejected.
The slice-130 warning still stands as the first check: a module
with an L4 static importer cannot be pinned up — this slice's
importer had exactly one static importer, at L5, so it did not
bite; but check the `from ...tools import X` shape first,
because those legs attribute to the `tools` package, not to the
module, and a naive grep for the module name overstates the
importer set. One more note for the next slice: scenario E here
also removes two of the forbidden cognition/surfaces boot-wiring
lines as a side effect of re-layering agents — never run it, and
never mistake its removals for a fix.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 7 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the offline pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)
- `test_gapfix_offline_host.py::test_ensure_offline_sync_job_registers`
  fails pre-existing at base (identity assertion on scheduler
  re-registration, proven alone at base) — unrelated to layering,
  left for whoever owns the scheduler seam.

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_offline_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 151 → 152 (both mentions).
- `docs/CAPS_SWEEP_SLICE136.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s136/` —
  `upward_violations_before.txt` (8, base),
  `upward_violations_after.txt` (7),
  `neighbours_before.txt` / `neighbours_before.xml` (243: 239/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (244: 239/4/1,
  the 4th failure the proven slots flake),
  `owntests_before.txt` / `owntests_before.xml` (40: 39/1, the 1
  pre-existing),
  `owntests_after.txt` / `owntests_after.xml` (40: 39/1, identical),
  `owntest_flake_alone.txt` (pre-existing failure alone at base),
  `slots_flake_alone_after.txt` / `slots_flake_alone_base.txt`
  (slots flake passes alone, after-worktree and base),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/offline 8 -> 7, 0 added, accepted;
  B offline_host -> L4 8 -> 8, net zero, rejected; C extended
  chain 8 -> 9, +2, mechanically rejected; D both 8 -> 8, net
  zero, rejected; E agents package -> L4 8 -> 520, +515,
  mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (30 tests: 28/2),
  `layering_after.txt` / `layering_after.xml` (31 tests: 29/2),
  `doctor.log` (exit 0, single attempt, ~224 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `ebea5be0`
  used for the fail-on-base check of the new test and the slots
  flake proof).
