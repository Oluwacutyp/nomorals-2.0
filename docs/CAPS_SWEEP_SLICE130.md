# Caps sweep — slice 130: the social/chat/packs subgroup (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–129
worked them down to **14**, all class (b). This slice resolves the
`social/chat/packs.py` subgroup — its single line, against the target
`games.onboarding` — by moving the consumed piece down: the
tutorial-chain data (`TUTORIAL_STEPS`, `TUTORIAL_STEPS_ORDER`,
`ACTION_TO_STEP`) moves out of the L5 onboarding engine into a new
stdlib-only leaf module `games/tutorial_steps.py`, pinned L1, and
packs re-points its one lazy import at the leaf. The violation count
drops 14 → **13**. This is the first slice in the 116–129 run whose
fix is NOT the T1.6 importer pin: pinning `social/chat/packs` at L5
was simulated and FAILS MECHANICALLY (14 -> 14 — the packs line
leaves, `tgbot_buttons.py:1319` arrives), and pinning the whole
onboarding engine down is mechanically clean but role-wrong. No other
debt group was touched (not the other 8 L4 → L5 lines, nor the 5
`cognition/surfaces.py` L3 → L5 boot-wiring items);
`test_dynamic_imports_are_frozen` (6 dynamic imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s130`, base `27bede98` (slice
129 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s130/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s130/upward_violations_before.txt`):
   **14 unique lines**. The 1 packs line is at
   `social/chat/packs.py:1649` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the leg is a read of pure data, not composition over the engine,
   so the data moves down to a leaf instead of the importer or the
   engine being re-layered. The importer pin, the target-down pin
   and the chain were all simulated the same way and rejected with
   evidence.
4. Simulated the move in a scratch worktree at base before editing
   the branch (`~/workspace/cap-sweep-scratch/s130/sim-wt`, the
   identical change applied there first): the test's own
   `scan_layering` there reads **14 -> 13, exactly the 1 packs
   line removed, 0 added** (`upward_violations_sim.txt`). The
   change was then copied verbatim into the branch
   (`diff` of the two trees: identical) and re-verified there.
5. Implemented the move, then proved behaviour unchanged with
   probes and before/after runs of the neighbour set and the
   touched modules' own test files.

## The 1 line

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `social/chat/packs.py:1649` | `nomorals.games.onboarding` | `TUTORIAL_STEPS` |

The import is lazy — inside `_v_getting_started`, the
getting-started pack's `games` verb — and the test's scan counts
lazy imports (ast.walk), so it is a real violation, not a
top-level-only artifact.

## Decision, with evidence

### The line (`:1649`, the tutorial chain) — MOVE THE DATA DOWN

The `games` verb renders the tutorial chain as a guided path:
for each step it prints position, title, a copyable `/command`
and the description, with the chain's pre-catalog `"quest"` step
remapped to today's `/quests` (never a dead command). That is all
it takes from `games/onboarding.py` — one read-only tuple of step
dicts. It never touches the boost machinery: no boost, no ledger,
no starter gear, no fingerprints, no reward function. The
consumed piece is pure data (7 step dicts built by the
`_tutorial_step` helper, plus the order tuple and the
action-name map), and pure data with no dependencies is a leaf —
so the leaf moves down and the engine stays where it is.

### The new leaf — `games/tutorial_steps.py` (L1, NEW)

| Fact | Evidence |
|---|---|
| Content | The tutorial-chain block moved verbatim out of `games/onboarding.py` (`:162`–`:237`): `_tutorial_step`, `TUTORIAL_STEPS_ORDER`, `TUTORIAL_STEPS` (7 steps), `ACTION_TO_STEP`. Verified byte-identical after the move (moved-block vs new-file diff: no differences, modulo the module docstring/header). |
| Own imports (`max_imported` 0) | Stdlib only (`typing.Any`). Zero `nomorals` imports — confirmed by the test's own `imported_nomorals` (empty list, asserted in the new test). |
| Static importers (`min_importer` 4) | Two: `social/chat/packs` (L4, `:1651` after the fix, the re-pointed leg) and `games/onboarding` itself (L5, the top-of-file re-export import). So 0 <= 1 <= 4. |
| Pin rule | 0 <= 1 <= 4 ✓ — L1, the autonomy.knobs shape (slice 110): a stdlib-only leaf living in an L5 package. |
| No duplication | One definition: `games/onboarding` imports the three names from the leaf and re-exports them (`__all__` unchanged), `games/__init__` keeps re-exporting `TUTORIAL_STEPS` from onboarding, and every existing reader (`runtime_games`, `cmdline/commands/game`, `tools/games`, `games/engine`, `games/fresh_start`, `games/game_quests`, the tests) reads the same objects. Identity proven by probe: `onboarding.TUTORIAL_STEPS is tutorial_steps.TUTORIAL_STEPS`, and the same for `TUTORIAL_STEPS_ORDER`, `ACTION_TO_STEP`, and `games.TUTORIAL_STEPS`. |

### The importer — `social/chat/packs` stays L4

| Fact | Evidence |
|---|---|
| Role | The experience-packs system (Living Chat P4): 27 declarative packs, a durable JSON store, home cards and native verbs — an L4 chat surface, not a composition over an L5 organ. Only ONE of its seven static nomorals imports reaches above L4, and it is the data read above. |
| Own imports (`max_imported` 4 after the fix) | `social.chat.action_schema` `:50`, `living_cards` `:284`, `control` `:1310`, `creation` `:1528`, `expression` `:1547`, `typography` `:1750` (all L4) + `games.tutorial_steps` `:1651` (L1). Before the fix the peak was 5 via the onboarding leg. |
| Static importers (`min_importer` 4) | Exactly one: `social/chat/tgbot_buttons.py:1319` (L4, the lazy `pack_inline_articles` import inside `inline_results_for` — deliberately local, with a comment: the pack registry imports the action schema, which imports tgbot_buttons, so a module-level import would cycle). |
| Pin rule for L5 | 5 <= 5 <= 4 ✗ — FAILS. The pin cannot cover this module while tgbot_buttons reads it from L4. |

### The target module — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `games/onboarding` | 1 (`core.limits` `:74`, `core.logging_setup` `:75`, plus the leaf re-export after the fix) | 4 (packs `:1649` before the fix; `games/engine`, `games/fresh_start`, `games/game_quests`, `tools/games`, `agents/partner/runtime_games` at L5; `cmdline/commands/game` at L7; `games/__init__` re-export) | **Stays L5: pinning it down is mechanically clean (14 -> 13, 0 added, scenario B) but REJECTED ON ROLE** — it is the 1,110-line onboarding engine (7-day boost with exact multipliers, starter gear, verified-identity anti-farming fingerprints, the onboarding ledger, reward payouts, tutorial progress), i.e. games application logic, not L4 foundation. Only ~70 of its lines are the tutorial data; re-layering the whole engine as foundation to fix a data read mis-states what it is and would let any L4 module import `apply_boost_for_player` and friends (slices 120/122/127: mechanically clean yet role-rejected). The data split fixes the same line without touching the engine's layer. |
| `games` (package) | 5 (its `__init__.py` re-exports the engine incl. `TUTORIAL_STEPS` `:65`) | none | Stays L5; the `:1649` leg attributes to the `onboarding` submodule before the fix and to the new leaf after it, never to the package. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, four
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted; scenario C additionally verified for real in the
scratch worktree, `sim-wt`, where the test's own scan reads
14 -> 13).

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`social/chat/packs`) | 14 → **14**: 1 removed, **1 ADDED** — mechanically rejected: `social/chat/tgbot_buttons.py:1319 (L4) imports nomorals.social.chat.packs (L5)`. The T1.6 pin shape fails here because packs, unlike the tools/* surfaces of slices 116–129, HAS an L4 static importer (the inline-query surface reads `pack_inline_articles` from it). |
| B. Chain: the target engine → L4 (`games/onboarding`) | 14 → **13**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (see the target table above): the 1,110-line boost/ledger/anti-farming engine is not L4 foundation; only its tutorial data is a leaf. |
| C. Move the consumed piece down (TUTORIAL_STEPS → new L1 leaf `games/tutorial_steps`; packs re-points, onboarding re-exports) | 14 → **13**: the 1 packs line removed, **0 added** ✓ — accepted. Modelled in-memory in `simulate_all.py` and verified for real in `sim-wt` (14 -> 13, same diff). |
| E. Chain: packs → L5 + tgbot_buttons → L5 | 14 → **39**: 1 removed, **26 ADDED** — the cascade that kills the importer-pin chain outright: tgbot_buttons is imported from L4 by 26 legs across `anime/present`, `community/parties`, `marketing/competitor` and the whole `social/chat` surface (`action_schema`, `adaptive_buttons`, `content_buttons`, `control`, `hub`, `local`, `sms`, `telegram` ×13, `web`, `whatsapp`). Re-layering the Telegram button surface as L5 to fix one pack line is not a fix. |

- **Re-point at a lower-layer home.** No lower-layer home for the
  tutorial data existed (tree-wide grep: `TUTORIAL_STEPS` was
  defined only in `games/onboarding.py`, re-exported by
  `games/__init__.py`) — so the move creates the home instead of
  finding one. Re-pointing at `games/__init__` would still be L5.
- **Inject the steps via `facts`.** Rejected as a behaviour
  change: `apply_verb`'s only production caller
  (`agents/partner/runtime_expression.py:3235`, via `_pack_facts`)
  could pass the steps, but direct `apply_verb` callers — the
  tests, and any other surface driving a verb — would silently
  degrade to the "games track is unavailable here" fallback.
  The verb's contract is that the chain always renders; the
  leaf keeps that contract for every caller.
- **Split the module** (move some packs into a new L5 module,
  leaving the rest at L4). Rejected as vacuous: the violation is
  one lazy import inside one verb of one pack; the module is one
  pack system, and the data it needs is the thing that moves.
- **Pin `social/chat/packs` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:1649` leg at base; 4 after the fix —
  either way L5 is the only pin that would cover the leg, and it
  fails on the importer side).
- **Re-pin any other module.** No other pin was changed; the
  remaining 13 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `nomorals/games/tutorial_steps.py` | NEW (86 lines): the tutorial-chain data moved verbatim from `games/onboarding.py` (`:162`–`:237`) — `_tutorial_step`, `TUTORIAL_STEPS_ORDER`, `TUTORIAL_STEPS`, `ACTION_TO_STEP` — plus a module docstring stating the leaf contract and `__all__`. Stdlib only. |
| `nomorals/games/onboarding.py` | The moved block replaced by a top-of-file `from .tutorial_steps import (ACTION_TO_STEP, TUTORIAL_STEPS, TUTORIAL_STEPS_ORDER)` (kept at the top: a mid-file import drew a new E402, caught by ruff after and fixed before commit) plus a section comment; `__all__` unchanged. Net −63 lines. |
| `nomorals/social/chat/packs.py` | The lazy import (`:1649` at base, `:1651` after the longer comment) re-pointed at `...games.tutorial_steps`; its comment updated (was "from games/onboarding.py", now names the leaf and slice 130). |
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.games.tutorial_steps` → 1, after `tools/hub_server`); new `test_games_tutorial_steps_leaf_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 145 → 146 (both mentions). |
| `docs/CAPS_SWEEP_SLICE130.md` | This doc. |

`MODULE_PINS` goes 145 → 146 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the same tuple objects flow through every
existing path (identity proven by probe).

### The new test

`TestLayering.test_games_tutorial_steps_leaf_pin`
asserts the leaf contract: the pin value
(`games/tutorial_steps` 1, `social/chat/packs` still 4,
`games/onboarding` still 5, `games` still 5, the importers
still L4/L5), the leaf imports no nomorals module at all, packs
no longer statically imports `games.onboarding` (it imports
`games.tutorial_steps`), the engine re-exports the same objects
(`onboarding.TUTORIAL_STEPS is tutorial_steps.TUTORIAL_STEPS`,
likewise the order and the action map, and `games.TUTORIAL_STEPS`
is the same object; 7 steps; `normalize_step_id("/math")` →
`"tutorial_math"`; `tutorial_steps()` returns 7), and the
the re-pointed leg still runs — the getting-started pack's `games`
verb renders the chain in order with a copyable command per
step (`<code>/math</code>` present) and the quest → quests
remap (`<code>/quests</code>` present, no `<code>/quest</code>`).
No earlier test drove this verb.

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `27bede98`
  (`~/workspace/cap-sweep-scratch/s130/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 5, not 1:
  `AssertionError: 5 != 1`).

## Before / after

### `tests/test_layering.py` (24 tests → 25 tests)

| test | before (base `27bede98`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 14 violations | FAIL — **13 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_games_tutorial_steps_leaf_pin` | — (new; FAILS on base) | **PASS** |
| other 22 tests | PASS | PASS |

Before: 22 passed / 2 failed. After: 23 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted packs line —
`social/chat/packs.py:1649`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 13 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 237 tests → 238)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 237 | 238 (+1 new test) |
| passed / failed / skipped | 233 / 3 / 1 | **234 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched modules (4 files)

`test_living_chat_p4.py` (packs), `test_onboarding.py`,
`test_games_slice4.py`, `test_caps_slice33.py` (onboarding
readers).

| | before | after |
|---|---|---|
| collected | 119 | 119 |
| passed / failed / skipped | **119 / 0 / 0** | **119 / 0 / 0 — identical** |

(After the final import-placement fix the set was re-run with
the new pin test added: 120 cases, 120 passed, 0 failed.)
The move changes no behaviour — the same objects, the same
rendering — and the identical 119/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.games.tutorial_steps` 1, `nomorals.social.chat.packs` 4,
`nomorals.games.onboarding` 5, `nomorals.games` 5.
`MODULE_PINS`: 146.

Behaviour probes (before/after outputs identical except the one
added identity line in the after-probe):
- `games.TUTORIAL_STEPS is onboarding.TUTORIAL_STEPS` → True.
- `onboarding.TUTORIAL_STEPS is tutorial_steps.TUTORIAL_STEPS`
  → True (after only); likewise the order and the action map.
- `len(TUTORIAL_STEPS)` 7, `tutorial_steps()` 7,
  `normalize_step_id("/math")` → `tutorial_math`.
- The `games` verb renders 16 lines: the chain in order, step 1
  `Learn /math — <code>/math</code>`, the quest step as
  `<code>/quests</code>`.
- Full probe scripts: `~/workspace/cap-sweep-scratch/s130/probes_out.txt`
  (before), `~/workspace/cap-sweep-scratch/s130/probes_after.txt`
  (after), `~/workspace/cap-sweep-scratch/s130/sim_probes.txt`
  (sim worktree).

### Ruff on touched files

- Before (base blobs): **5 errors** — `test_layering.py` 3 (the
  same pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–129
  recorded), `onboarding.py` 1 pre-existing `UP035`
  (`Callable` from `typing`), `packs.py` 1 pre-existing `UP037`
  (quoted annotation).
- After: **5 errors, identical codes** — `test_layering.py` 3
  (shifted line numbers only), `onboarding.py` 1 (`UP035`),
  `packs.py` 1 (`UP037`); the new `tutorial_steps.py` is clean.
  Note: the first after-count was 6 — the mid-file re-export
  import in `onboarding.py` drew a new `E402` (module-level
  import not at top of file). It was fixed before commit by
  moving the import to the top of the module (the section
  comment still names the leaf); the simulation worktree was
  mirrored with the same fix and its scan re-run (still 13).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s130/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s130/tmp`.

- Exit code: **0**, single attempt, ~239 s (~4.0 min), captured
  directly from the foreground run. No retry was needed (unlike
  slice 128's killed attempt 1).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 86.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–129.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s130/doctor.log`.

## Leftovers

### Remaining violations: 13 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `social/chat/packs` subgroup is 1/1
closed. The remaining 8 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 129's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 8 singletons | 1 each | `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/health_standalone.py`, `tools/integrations.py` (`expose`), `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 8 singletons, one decision each —
the same per-line shape as this slice. Note for the next slice:
this slice broke the 116–129 run of importer pins — the packs
line shows the T1.6 shape is not universal (a module with an L4
static importer cannot be pinned up), so each remaining
singleton needs its importer table checked before assuming the
pin.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 13 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the packs move — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `nomorals/games/tutorial_steps.py` — NEW (105 lines, the moved
  tutorial-chain data leaf, pinned L1).
- `nomorals/games/onboarding.py` — moved block out, top-of-file
  re-export import + section comment (−63 lines net).
- `nomorals/social/chat/packs.py` — `:1649` re-pointed at the leaf
  + comment.
- `tests/test_layering.py` — 1 new pin + comments; new
  `test_games_tutorial_steps_leaf_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 145 → 146 (both mentions).
- `docs/CAPS_SWEEP_SLICE130.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s130/` —
  `upward_violations_before.txt` (14, base),
  `upward_violations_after.txt` (13),
  `neighbours_before.txt` / `neighbours_before.xml` (237: 233/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (238: 234/3/1),
  `owntests_before.txt` / `owntests_before.xml` (119, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (119, identical 0 failures),
  `owntests_after2.txt` / `owntests_after2.xml` (120 incl. the new
  test, 0 failures — re-run after the import-placement fix),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin packs 14 -> 14, 1 added, mechanically
  rejected; B onboarding -> L4 14 -> 13, 0 added, role-rejected;
  C move data down 14 -> 13, 0 added, accepted; E packs +
  tgbot_buttons -> L5 14 -> 39, +26, cascade-rejected),
  `dump_violations.py`, `probes_out.txt` /
  `probes_after.txt`, `sim_probes.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (24 tests: 22/2),
  `layering_after.txt` / `layering_after.xml` (25 tests: 23/2),
  `upward_violations_sim.txt` / `upward_violations_sim2.txt` (13,
  scratch-worktree proof of the move, before and after the
  import-placement fix),
  `doctor.log` (exit 0, single attempt, ~239 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `27bede98`
  used for the fail-on-base check of the new test), `sim-wt/` (the
  scratch worktree at base where the move was simulated for real
  before being copied verbatim to the branch).
