# Caps sweep — slice 137: the tools/shows singleton (1 violation)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–136
worked them down to **7**, all class (b). This slice resolves the
`tools/shows.py` subgroup — its single line, against the target
`nomorals.tools.autonomy` — by pinning the importer at L5 as a
genuine composition surface, in the T1.6 shape (slices 116–129,
131–136). The violation count drops 7 → **6**. Unlike slice 130's
packs line, this importer has NO L4 static importer at all — its
only static importer sits at L7 — so the pin rule holds cleanly
here; the slice-130 warning was checked first and does not bite. No
other debt group was touched (not the other L4 → L5 singleton
`tools/travel.py`, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s137`, base `f3a641d8` (slice
136 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s137/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s137/upward_violations_before.txt`):
   **7 unique lines**. The 1 shows line is at
   `tools/shows.py:313` — the same violation slice 109/116
   listed, line number confirmed at base.
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix for the single line with evidence (see below):
   the importer is a genuine composition surface over the L5
   autonomy tool's show readers, with one static importer at L7 and
   none below — the T1.6 pin. The target-down chain was simulated
   the same way and rejected on mechanics (and role).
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
| 1 | `tools/shows.py:313` | `nomorals.tools.autonomy` | `_show_pulse_sections`, `_show_research_sections` |

The import is a lazy import inside the `tick` branch of
`run_shows` (`:313`), guarded by try/except — the tick composes
due episodes from the pulse + research readers, and without them
it runs with `pulse = research = None`. The target is the L5
autonomy tool (`tools/autonomy.py`, 2,647 lines) — the
agent-composed autonomy capability, not a small organ leaf — so
the decision below checks carefully what the imported names
actually are and whether this module composes that tool or reaches
for a helper that belongs lower.

## Decision, with evidence

### The line (`:313`, the shows tick) — PIN THE IMPORTER L5

The `shows` tool is the shows brain tool — "action-dispatched
over the organ's store + composer + scheduler — the same code
the chat handler and the tick run" (its own docstring) — over the
L2 shows organ, and for its tick action over the autonomy tool's
show readers: `_show_pulse_sections` (the latest STORED morning
briefing's sections, read-only) and `_show_research_sections`
(fresh explore claims, the same read the briefing's
ExploreTrendsProvider performs). Those are the same readers the
autonomy tool's own tick runs (`tools/autonomy.py:2028-2029`,
the same `run_show_schedule_tick_once` call) — the shows tick
reuses the autonomy tick's material, it does not duplicate it.
That is what the tool IS, not a mechanical reach.

### The importer — `tools/shows` pins L5

| Fact | Evidence |
|---|---|
| Role | The shows brain tool surface over the L2 shows organ plus, for tick only, the L5 autonomy tool's show readers (see above). Same shape as `tools/health_standalone` (slice 133), `tools/models_provision` (slice 135) and `tools/offline` (slice 136): a genuine L5 composition, not an L4 foundation tool. |
| Own imports (`max_imported` 5) | The `:313` autonomy leg (L5) + `core.logging_setup` `:26` (L1) + the shows organ `:52`/`:133`/`:290`/`:309` (L2) + `publicface.publish` `:61` (L2). Nothing else. |
| Static importers (`min_importer` 7) | ONE, at L7: `cmdline/commands/shows.py:24` (the `nm shows` CLI — `from ...tools.shows import run_shows`). So 5 <= 5 <= 7 satisfies the pin rule. |
| Pin rule | 5 <= 5 <= 7 ✓ — the T1.6 shape. |
| Side repair | The pin also repairs `tools/autonomy`'s own pin rule: its minimum static importer was this module at L4, so 5 <= 5 <= 4 failed on exactly the line this pin removes; once pinned, the autonomy tool has no static importer below L5 (`cmdline/commands/agency` L7 is its only other static importer). |
| Slice-130 check | No L4 static importer exists: the registry loads the module dynamically by dotted name (`registry.py:3639 "shows"`), and the one apparent importer is the L7 CLI, verified with the test's own `imported_nomorals` (the diagnose's importer list contains only it). The slice-130 failure mode does not bite. |

### The target tool — diagnosed, not pinned down

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `tools/autonomy` (L5) | 5 (autonomy.weakness/presence/patterns/idle, agents.notifier/morning_briefing, agency.wiring, impossible.*, and 90+ more L5 legs across the 2,647-line tool) | 4 — this module, `:313` (the only one below L5; the other is `cmdline/commands/agency` L7) | **Stays L5: pinning it down is mechanically catastrophic** (7 → 104, +98, scenario B — it strands 98 L5 legs; the extended chain adds 25 more, 7 → 129, scenario C) and role-wrong (the 2,647-line agent-composed autonomy capability, pinned L5 with the modules it composes since the T1.6 split, not L4 foundation). |
| `agents/morning_briefing` (L5) | 5 (agents.render/news/goals/weather, health.coach/patterns/drift, agents.notifier, and more) | 5 | Stays L5; the morning briefing the readers read. Pinning it down with the autonomy tool adds 25 (scenario C). |
| `tools` (package, L4) | 4 (its own registry) | none | Stays L4; the tools package. Re-layering the whole package at L5 gives 7 → 92, +87 (scenario E). |
| `tools/registry` (L4) | 4 | 4 | Stays L4; the registry that loads the tool dynamically by dotted name. |
| `shows/scheduling`, `shows/composer`, `shows/store` (L2) | 2 / 2 / 0 | 2 (their own organ) — tools/shows at L4 or L5 is above them either way | Stay L2; the pin moves their importer up, never down, so no pin rule of theirs changes. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS`/`LAYERS` and
reverted). Like slices 132–136, this slice is bounded by
MECHANICS as well as role: the chain-down scenarios fail on the
numbers catastrophically, not just on role — the largest blow-up
since slice 132's packs chain (+26) and slice 136's agents chain
(+515) in shape, though smaller than the latter.

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`tools/shows`) | 7 → **6**: 1 removed, **0 added** ✓ — accepted. The importer is a genuine composition surface, has no static importer below L7, and the pin also repairs tools/autonomy's own pin rule. |
| B. Chain: the autonomy tool → L4 (`tools/autonomy`) | 7 → **104**: 1 removed, **98 added** — FAILS MECHANICALLY (98 of the tool's own L5 legs arrive, agents.notifier ×20+ among them), and role-wrong (the L5 agent-composed autonomy capability by design). |
| C. Chain extended: tools/autonomy → L4 + agents/morning_briefing → L4 | 7 → **129**: 1 removed, **123 added** — FAILS MECHANICALLY (the briefing strands 25 more L5 legs of its own), and role-wrong. |
| D. Chain: importer → L5 + tools/autonomy → L4 | 7 → **104**: 1 removed, **98 added** — FAILS MECHANICALLY (same as B; the autonomy leg of the pair is the same mis-statement). Redundant with A anyway. |
| E. Chain: the whole tools package → L5 (`LAYERS` entry) | 7 → **92**: 2 removed, **87 added** — FAILS MECHANICALLY (every L4 importer of an unpinned tools/* module arrives — browser captcha solvers, media downloaders, skills, community/registry — and it also removes the forbidden `tools/travel.py` line as a side effect, which is not a fix). |

- **Move the consumed piece down.** Rejected on mechanics, not
  just role: the consumed names are NOT a small data/helper leaf
  like slice 130's tutorial chain. `_show_pulse_sections`
  (`tools/autonomy.py:152`) reads the stored morning briefing via
  `agents.morning_briefing` (L5) and `_show_research_sections`
  (`:188`) reads the same briefing plus `media.explore` (L4) —
  the readers themselves import L5, so moving them verbatim into
  a low-layer leaf strands the same leg in a new home. Moving the
  briefing down means moving the L5 morning-briefing organ, which
  is scenario C under another name.
- **Re-point at a lower-layer home.** No lower-layer home exists:
  each consumed name is defined only in the L5 autonomy tool
  (`_show_pulse_sections` at `tools/autonomy.py:152`,
  `_show_research_sections` at `:188`). Re-pointing at the shows
  organ gives only the store/composer/scheduler, not the briefing
  or explore readers — the tick would have no material to compose
  from.
- **Inject the readers via `facts` / a factory.** Rejected as a
  behaviour change with no layering gain: the tool's contract is
  that `/shows` works for every registry caller (the registry
  loads it by dotted name with no per-caller wiring), and the
  `nm shows` CLI calls `run_shows` directly — an injected reader
  would move the import to the caller, not remove the composition.
- **Pin `tools/shows` below L5.** Fails on its own imports
  (`max_imported` 5 via the `:313` leg — L5 is the only pin that
  covers the leg).
- **Re-pin any other module.** No other pin was changed; the
  remaining 6 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.shows` → 5, after `nomorals.tools.autonomy`); new `test_tools_shows_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 152 → 153 (both mentions). |
| `docs/CAPS_SWEEP_SLICE137.md` | This doc. |

`MODULE_PINS` goes 152 → 153 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. No shim, no duplication, no
behaviour change: the pin re-layers the composer, it does not
remove the composition. No production code file changed at all —
the fix is one pin entry plus its test. No stale layer comment
needed fixing in the production module: its docstring claims no
layer (it says the tool is "action-dispatched over the organ's
store + composer + scheduler"), and no comment in it describes
it as L4.

### The new test

`TestLayering.test_tools_shows_composition_pin`
asserts the pin contract: the pin values
(`tools/shows` 5, `tools` still 4,
`tools/autonomy` still 5, `cmdline.commands.shows` 7), the module
still statically imports `nomorals.tools.autonomy` (the pin
re-layers the composer, it does not remove the composition), the
`:313` leg still runs — on a tmp home the tool lists (empty),
creates a show, shows it, composes an episode, checks a schedule
parses, and ticks (no material yet — the readers return [] with
no briefing stored — so the due show is skipped, never crashed),
and an unknown action fails honestly — and the consumed readers
themselves run and return [] on that home, and the registry seam
still attaches the tool and answers through it — and the tool's
only production static importer is exactly
`cmdline.commands.shows` (computed with the test's own scan
functions over `iter_modules`, not assumed — with the note that
the registry still loads it dynamically by dotted name
(`registry.py:3639 "shows"`, with the census comment).

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `f3a641d8`
  (`~/workspace/cap-sweep-scratch/s137/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`, `newtest_base.txt`).
- One test-authoring fix during the run: `create` takes its title
  in `target`, not `title` (the first version asserted "show
  created" and got "shows create needs a title"); the episode
  action is the one that takes `title`.

## Before / after

### `tests/test_layering.py` (31 tests → 32 tests)

| test | before (base `f3a641d8`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 7 violations | FAIL — **6 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_shows_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 29 tests | PASS | PASS |

Before: 29 passed / 2 failed. After: 30 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 1
deleted shows line —
`tools/shows.py:313 (L4) imports nomorals.tools.autonomy (L5)`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 6 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 244 tests → 245)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 244 | 245 (+1 new test) |
| passed / failed / skipped | 240 / 3 / 1 | **241 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable) | **identical name** |

The +1 collected is the new test (passed). No new failure was
introduced — and no slots flake appeared in either run this
slice (unlike slice 136's after-run). One mode note, honestly
reported: `test_16_layering_green` failed with an
`AssertionError` in the before-run but with a
`subprocess.TimeoutExpired` (300 s) in the after-run. That is
NOT a regression from this slice: the layering file already
takes ~300 s at base (standalone before-run: ~301 s, after-run:
~306 s), so the test's 300 s subprocess timeout is a coin flip
at base already — proven by running `test_16` alone on the
pristine base worktree, where it ALSO times out
(`test16_alone_base.txt`, 302 s), and alone after, where it
times out the same way (`test16_alone_after.txt`, 302 s). Same
test, same failing expectation, mode only. The timeout margin is
a leftover for a later slice: every new pin test grows the
layering file further past 300 s.

### Own test files of the touched modules (3 files)

`test_shows.py` (the shows composer), `test_shows_scheduling.py`
(the scheduling tick) and `test_shows_wiring.py` (the /show
control wiring) — the shows organ the tool composes, plus the
tick the `:313` leg drives. (`test_gapfix_show_web.py` is the
media mocap show's web export, a different organ with the same
name, and was not run as an own file.)

| | before | after |
|---|---|---|
| collected | 43 | 43 |
| passed / failed / skipped | **43 / 0 / 0** | **43 / 0 / 0 — identical** |

The pin changes no behaviour — the same tool, the same readers —
and the identical 43/0/0 confirms it.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.shows` 5, `nomorals.tools` 4,
`nomorals.tools.autonomy` 5,
`nomorals.cmdline.commands.shows` 7.
`MODULE_PINS`: 153. Violations: 6.
Full probe: `~/workspace/cap-sweep-scratch/s137/diagnose.txt`.

### Ruff on touched files

- Before: **3 errors** — `test_layering.py` 3 (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–136
  recorded), `ruff_before.txt`.
- After: **3 errors, identical codes** — `test_layering.py` 3
  (the same `SIM108` ×2 / `SIM102` ×1, line numbers shifted
  only: SIM108s +22 from the pin comment, SIM102 +153 from the
  pin comment + new test), `ruff_after.txt`. No new error was
  introduced; the pre-existing ones are left alone (out of scope
  for this slice).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s137/nm_home`), run from inside
the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s137/tmp`.

- Exit code: **0**, single attempt, ~248 s (~4.1 min), captured
  directly from the foreground run. No retry was needed.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 84.3GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–136.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s137/doctor.log`.

## Leftovers

### Remaining violations: 6 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `tools/shows` subgroup is 1/1
closed. The remaining 1 L4 → L5 line is a singleton (from
the after-list, measured — matches slice 136's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 1 singleton | 1 | `tools/travel.py:52` (`travel.control`) — its own decision. |

Recommended next: the travel singleton — the same per-line shape
as this slice. Note for the next slice: this slice's chain was
bounded by MECHANICS as well as role, and in the biggest shape
yet short of slice 136's agents chain — the single-target chain
is not a blow-up but a CATASTROPHE (7 → 104, +98, scenario B:
the autonomy tool strands 98 L5 legs), the extended chain still
fails (7 → 129, +123, scenario C), and the whole-organ chain
gives 7 → 92, +87 (scenario E) — like slices 132–136, unlike
slices 116–131, where the chain was mechanically clean and only
role-rejected. The slice-130 warning still stands as the first
check: a module with an L4 static importer cannot be pinned up —
this slice's importer had exactly one static importer, at L7, so
it did not bite; but check the `from ...tools import X` shape
first, because those legs attribute to the `tools` package, not to
the module, and a naive grep for the module name overstates the
importer set. One more note for the next slice: scenario E here
also removes the forbidden `tools/travel.py` line as a side effect
of re-layering tools — never run it, and never mistake its
removals for a fix. And: `test_16_layering_green`'s 300 s
subprocess timeout is already marginal at base (the layering file
takes ~301 s there) — every further pin test pushes it further
past the timeout, so a later slice should address the timeout
itself (longer timeout, or a faster layering file), not treat each
new TimeoutExpired as a regression.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 6 class-(b)
  violations are repaired — and its 300 s timeout is already
  marginal at base (see above).
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the shows pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + evidence comment;
  new `test_tools_shows_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 152 → 153 (both mentions).
- `docs/CAPS_SWEEP_SLICE137.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s137/` —
  `upward_violations_before.txt` (7, base),
  `upward_violations_after.txt` (6),
  `neighbours_before.txt` / `neighbours_before.xml` (244: 240/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (245: 241/3/1,
  the same 3 failure names),
  `owntests_before.txt` / `owntests_before.xml` (43: 43/0/0),
  `owntests_after.txt` / `owntests_after.xml` (43: 43/0/0, identical),
  `test16_alone_after.txt` / `test16_alone_base.txt` (test_16 times
  out alone both after and on the pristine base — pre-existing
  marginal timeout, mode only),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin tools/shows 7 -> 6, 0 added, accepted;
  B tools/autonomy -> L4 7 -> 104, +98, mechanically rejected;
  C extended chain 7 -> 129, +123, mechanically rejected;
  D both 7 -> 104, +98, mechanically rejected; E tools package
  -> L5 7 -> 92, +87, mechanically rejected),
  `dump_violations.py`, `ruff_before.txt` / `ruff_after.txt`,
  `newtest.txt`, `newtest_base.txt` (fail-on-base proof),
  `layering_before.txt` / `layering_before.xml` (31 tests: 29/2),
  `layering_after.txt` / `layering_after.xml` (32 tests: 30/2),
  `doctor.log` (exit 0, single attempt, ~248 s), `nm_home/` (fresh
  doctor home), `base-wt/` (pristine-base worktree at `f3a641d8`
  used for the fail-on-base check of the new test and the test_16
  base-alone proof).
- Interruption note (slice-124 handling): a runtime restart killed
  the first neighbours before-run mid-flight (0-byte
  `neighbours_before.txt`, no XML). The worktree was verified
  intact at `f3a641d8` with a clean status, and the whole
  neighbours before-run was re-run from scratch; the numbers above
  are from the re-run.
