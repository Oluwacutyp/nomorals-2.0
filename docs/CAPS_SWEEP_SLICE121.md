# Caps sweep — slice 121: the tools/federated_search.py subgroup (4 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–120
worked them down to **33**, all class (b). This slice resolves the
`tools/federated_search.py` subgroup — all 4 of its lines, against
FOUR target organs (`search.federated`, `search.status`,
`books.library`, `wisdom.corpus`) — by pinning the composed tool
module at L5, the T1.6 shape (slice 116 stream pin, slice 117
finance pin, slice 118 core_surfaces pin, slice 119 craft pin,
slice 120 sync pin). The violation count drops 33 → **29**. No
production file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
24 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s121`, base `49fccd15` (slice 120
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s121/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s121/upward_violations_before.txt`):
   **33 unique lines** (34 lines in the file: one header line). The 4
   federated_search lines are at `:44`, `:64`, `:88`, `:94` — the
   same violations slice 109/116 listed, line numbers confirmed at
   base (they were not recorded per-line in the slice 116 table).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER LINE / PER ORGAN, as the task required for
   this four-organ subgroup — and found all four legs are genuine
   composition, not mechanical reaches (see below), so one pin
   covers all four. The split-decision question was asked and
   answered with evidence per leg, not assumed.
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–120
   shape): 33 → 29, exactly the 4 federated_search lines removed,
   0 added.
5. Tested the pin-the-targets-down alternative the same way
   (`simulate_all.py`, scenarios B/C/D): the minimal 4-module chain,
   the 3-organ chain, and each single-leg pin — ALL fail
   mechanically, not just on role (see below).
6. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   modules' own test files.

## The 4 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `tools/federated_search.py:44` | `nomorals.search.federated` | `federated_search` (in `federated_search_tool`) |
| 2 | `tools/federated_search.py:64` | `nomorals.search.status` | `search_status` (in `search_status_tool`) |
| 3 | `tools/federated_search.py:88` | `nomorals.books.library` | `Library` (in `retrieve_tool`, books leg) |
| 4 | `tools/federated_search.py:94` | `nomorals.wisdom.corpus` | `CanonCorpus` (in `retrieve_tool`, wisdom leg) |

Note on the shape: unlike the sync/craft slices, these are LAZY
imports — each lives inside its tool function, not at module top
level (`:44` inside `federated_search_tool`, `:64` inside
`search_status_tool`, `:88`/`:94` inside `retrieve_tool` behind
try/except). The test's scan walks the whole AST, so laziness does
not exempt them — and it should not: the layering rule is about the
dependency, not the import site. The pin states the dependency's
level either way.

## Per-line / per-organ decisions, with evidence

### Line 1 (`:44`, `federated_search`, the `federated_search` tool) — PIN

The tool's headline action: one query across all sources (memory,
wisdom, books, docs, code, timeline, web backends, OSINT), legacy/
RRF fusion, honest skipped-source notes. `federated_search()` is
the search organ's fusion entry point (defined only in
`search/federated.py:308`); the tool exists only to drive it. The
probe drives it with `sources="web_tavily"` and gets the honest
skip (`sources_skipped: {'web_tavily': 'no API key configured
...'}`). There is no lower-layer home for the fused search — it IS
the search organ.

### Line 2 (`:64`, `search_status`, the `search_status` tool) — PIN

The honest backend-status report: which web backends and local
sources are configured, probe verdicts, key env names, never values.
`search_status()` is defined only in `search/status.py:77`. The
probe drives it and gets `web_backends` with `web_tavily`
unconfigured and its key env names. No lower-layer home — the
status function is the organ's own probe surface.

### Line 3 (`:88`, `Library`, the `retrieve` tool's books leg) — PIN

`retrieve` adapts the books library into a corpus for the L3
retrieval spine (`adapt_library(Library(context))`). `Library` is
the books organ's library class (defined only in
`books/library.py:777`). The same-name candidates do not apply:
`media/dj_desk.py:754` defines a `Library` too, but it is the DJ
desk's music library, not the books corpus — it cannot be adapted
as the books lane — and `games/trivia_forge.py:1565` is a
`LibraryQuestionSource`, a different class entirely. The probe's
keyword-mode retrieve returns `notes == []`, which proves this leg
constructed and ran (a failed import would have been caught and
noted as "books unavailable"). There is no lower-layer home for
the books corpus.

### Line 4 (`:94`, `CanonCorpus`, the `retrieve` tool's wisdom leg) — PIN

The mirror of line 3: `adapt_corpus(CanonCorpus(context))` adapts
the wisdom corpus into the spine's second lane.
`CanonCorpus` is defined only in `wisdom/corpus.py:298` (and it
itself imports `books.library` `:17` — the two corpora are linked
organs, not independent leaves). Same probe evidence as line 3:
`notes == []` proves the leg ran. No lower-layer home for the
wisdom corpus.

### The split question — asked per organ, answered the same way

This subgroup spans four organs, so a single pin was NOT assumed
honest for every line: each leg was checked for a mechanical reach
(a lower-layer name reached through an L5 module) versus genuine
composition. The verdict is the same for all four, on the same
evidence: each consumed name is defined ONLY in its L5 organ, each
leg is the tool's reason to exist for that action (the fused query,
the status report, the two spine lanes), and no leg has a
lower-layer home to re-point at or move down to. The one pin is
therefore the honest fix for all four lines — a split fix would
be four different spellings of the same wrong move (see the chain
simulations: every target-down variant adds violations).

### The composer pin — `tools/federated_search` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: the module's own docstring calls it "Brain tools for federated search + the retrieval spine", and the module exists only to drive the L5 search/books/wisdom organs across its three tools (`federated_search` / `search_status` / `retrieve`). Without that composition the module has no job. The L3 retrieval spine (`retrieval.spine`, `:82`) is the composition's engine; the L5 organs are its corpora. |
| Own imports (`max_imported` 5) | `core.policy` (L1, `:21`), `retrieval.spine` (L3, `:82`), `search.federated` (L5, `:44`), `search.status` (L5, `:64`), `books.library` (L5, `:88`), `wisdom.corpus` (L5, `:94`) — everything except the four organs is ≤ L3. |
| Static importers (`min_importer` — none) | **Zero production static importers**, per the test's own scan (diagnose.txt) and a tree-wide grep: the tools registry loads it dynamically by dotted name (`registry.py:3553` — `"federated_search"`), and the `nm search` CLI (`cmdline/commands/search.py`) imports the search organ directly (`...search`, `...search.status`), never the tool. The only importer anywhere is a test (`tests/test_retrieval_search_standalone.py:127` imports `register`). So 5 <= 5 <= (no importer) satisfies the pin rule. |
| Pin rule | 5 <= 5 <= ∞ ✓ (no static importer to bound it from above). |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. |

### The pin-the-targets-down alternative — TESTED, REJECTED (mechanically, every variant)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, seven
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin `tools/federated_search` → L5 (the fix) | 33 → **29**: the 4 federated lines removed, **0 added** ✓ |
| B. Chain: the 4 target modules → L4 (`search.federated`, `search.status`, `books.library`, `wisdom.corpus`) | 33 → **47**: 4 removed, **18 ADDED** — `search/federated.py` strands its `search.errors`/`model`/`sources`/`web` imports (5), `search/status.py` strands `search.sources`/`web` (2), `books/library.py` strands `books.limits`/`failures`/`mechanical`/`novel_engine` (4), `wisdom/corpus.py` strands `wisdom.errors`/`reading`/`hybrid`/`embeddings`/`vectorstore` (7). |
| C. Chain: the 3 organ packages → L4 (`search`, `books`, `wisdom` — the full re-layering) | 33 → **38**: 4 removed, **9 ADDED** — the organs' own L5 reaches strand: `books/forge.py:553` (`agents.search.engine`), `books/reading_engine.py:319` (`agents.notifier`), `books/tools.py:3267–3300` (`agents.apkforge.project`, `files.exhibit`/`store`, `museum` ×2), `wisdom/autonomy.py:297` (`games.trivia_forge`), `wisdom/chat_session.py:317` (`agents.notifier`). Fewer added than B (the organs move together) but still net-positive — and it re-layers three whole organs to fix 4 lines. |
| D1. Single: `search.federated` → L4 | 33 → **37**: 1 removed, **5 added** (its own `search.*` imports). |
| D2. Single: `search.status` → L4 | 33 → **34**: 1 removed, **2 added** (`search.sources`/`web`). |
| D3. Single: `books.library` → L4 | 33 → **36**: 1 removed, **4 added** (`books.limits`/`failures`/`mechanical`/`novel_engine`). |
| D4. Single: `wisdom.corpus` → L4 | 33 → **40**: 1 removed, **8 added** (its own `wisdom.*` imports plus `books.library`, still L5 in this variant). |

Every target-down variant fails mechanically: each target composes
its own L5 organ, so pinning any of them down strands its
intra-organ imports. (Slice 119's lesson holds here too — the chain
adds more than it removes — and unlike slice 120's sync chain, no
variant is even mechanically clean, so there is no role-vs-mechanics
judgement to make: the pin wins on mechanics alone.)

Per-module facts behind the rejection (from `diagnose.txt`):

| Module | `max_imported` | `min_importer` | Verdict |
|---|---|---|---|
| `search.federated` | 5 (`search.errors` `:60`, `search.model` `:63`, `search.sources` `:71`, `search.web` `:79`/`:291`, core L1, `preferences.reader` L2) | 4 (tools/federated_search `:44`) | No pin works alone: `max_imported` 5 > `min_importer` 4. Its other importers are L5 (`agents/partner/runtime_search` `:369`, `agents/pumpdesk/attention` `:95`, `agents/teachings` `:360`, `search/spine` `:29`) and L7 (`api/server` `:1284`). |
| `search.status` | 5 (`search.sources` `:18`, `search.web` `:19`) | 4 (tools/federated_search `:64`) | Same: no pin works alone. Other importers L5 (`agents/partner/runtime_search` `:331`) and L7 (`cmdline/commands/search` `:21`). |
| `books.library` | 5 (`books.limits` `:60`, `books.failures` `:61`, `books.mechanical` `:3577`, `books.novel_engine` `:3604`, `documents.*` L4, `memory.*`/`storage.*` L2/L3) | 4 (tools/federated_search `:88`) | Same: no pin works alone. Its other importers are L5 (`agents/partner/runtime` `:10227`, `agents/teachings` `:315`, `books/descriptors`/`standalone`/`tools`, `files/*`, `search/sources` `:60`, `tools/union_catalog` `:47`, `wisdom/corpus` `:17`) and L7 (`cmdline/commands/books`/`museum`). |
| `wisdom.corpus` | 5 (`books.library` `:17`, `wisdom.errors` `:18`, `wisdom.reading` `:19`, `wisdom.embeddings`/`vectorstore`/`hybrid`) | 4 (tools/federated_search `:94`) | Same: no pin works alone. Its other importers are L5 (`wisdom/autonomy` `:368`, `wisdom/ingestor` `:82`, `wisdom/keeper` `:10`). |
| `search` (package) | 5 (re-export surface over the submodules) | — (no static importer in the diagnose scan; the `nm search` CLI imports the submodules) | Stays L5; the `:44`/`:64` lines attribute to the submodules, not the package. |

### What was NOT done (tested, rejected)

- **Move the consumed pieces down.** The consumed names ARE the
  organs (`federated_search()`, `search_status()`, `Library`,
  `CanonCorpus`). There is no lower-layer home for any of them;
  moving them is moving the organs.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide, each name is defined only in its L5
  organ — see the per-line evidence; the `media/dj_desk` `Library`
  and `games/trivia_forge` `LibraryQuestionSource` same-name
  candidates are different classes, not substitutes).
- **Inject the organs into the tool.** Rejected: the tool is invoked
  by the tools registry by dotted name; there is no L5 caller in
  the registry path to inject from. Threading the corpora through
  the registry would move the L5 import into the L4 registry (a new
  violation there). The slice-112 `frame=` precedent does not
  transfer: the framer had exactly one L5 production caller; here
  there is none on the chat-tool path. (The L5 partner runtime and
  the L7 CLI import the organs directly — they are the callers that
  would inject, and they already sit above the module, which is
  what the pin states.)
- **Split the module** (move the `federated_search` tool into a new
  L5 module, leaving nothing at L4 — the whole file is the three
  tools). Rejected as vacuous: the file is a single `register` with
  three tools over the same four organs; there is nothing to leave
  behind at L4, so a split would be a rename for the same outcome
  as one pin.
- **Pin `tools/federated_search` below L5.** Fails on its own imports
  (`max_imported` 5 via the four organs).
- **Re-pin any other module.** No other pin was changed; the
  remaining 29 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.tools.federated_search` → 5, in the T1.6 agent-composition block after `tools.sync`); new `test_tools_federated_search_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 135 → 136 (both mentions). |
| `docs/CAPS_SWEEP_SLICE121.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 135 → 136 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched. One pre-existing oddity
noticed, not fixed (out of scope): the `search/__init__.py`
relative imports resolve to phantom `nomorals.search.__init__.*`
targets in the diagnose script's importer scan (the same quirk
slices 116/118/119/120 recorded for `stream`/`context`/`craft`/
`sync`) — the test's own `scan_layering` handles `__init__`
correctly and the package stays L5, untouched.

### The new test

`TestLayering.test_tools_federated_search_composition_pin` asserts
the composition contract: the pin value (`tools.federated_search`
5, the four organs still L5, `retrieval.spine` still L3, the
`tools` package still L4), the module still statically imports all
four L5 targets plus the L3 spine (the pin re-layers the composer,
it does not remove the composition), every leg still runs through
the same FakeRegistry drive as
`tests/test_retrieval_search_standalone.py`'s
`test_brain_tools_register` (federated_search honestly skips the
unconfigured web_tavily backend, search_status reports the
backends with web_tavily unconfigured, retrieve runs both corpora
through the spine in keyword mode with no hits and no notes — notes
== [] proves both legs constructed and ran), and the `nm search`
CLI still does NOT import the tool while still importing the search
organ.

- **Fail-on-base verified**: the new test was run in a pristine base
  worktree at `49fccd15`
  (`~/workspace/cap-sweep-scratch/s121/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).
- **One probe correction, not a code issue**: the probe script first
  drove `retrieve` in its default hybrid mode with context None and
  got `CorpusError: semantic index is empty; run
  build_semantic_index() after ingesting texts` — both corpora
  construct fine with context None, so the try/except around
  construction does not trigger; the failure is the wisdom corpus's
  semantic leg on an empty index. (The try/except wraps
  construction only, not the spine search — a pre-existing
  behaviour note, out of scope here: the tool raises honestly
  rather than answering silently.) Both the probe script and the
  test now drive retrieve in keyword mode for the clean leg, and
  assert the hybrid raise as the honest-empty-index behaviour.

## Before / after

### `tests/test_layering.py` (14 tests → 15 tests)

| test | before (base `49fccd15`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 33 violations | FAIL — **29 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_tools_federated_search_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 12 tests | PASS | PASS |

Before: 12 passed / 2 failed. After: 13 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 4
deleted federated_search lines — `:44` (search.federated), `:64`
(search.status), `:88` (books.library), `:94` (wisdom.corpus) —
and nothing else. No new pair appears. `test_no_upward_imports`
still fails — the remaining 29 are class-(b) debt, reported
explicitly, not claimed passing.

### Neighbours (9 files, 227 tests → 228)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 227 | 228 (+1 new test) |
| passed / failed / skipped | 223 / 3 / 1 | **224 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched modules (4 files, junitxml)

`test_retrieval_search_standalone.py` (imports
`nomorals.tools.federated_search`), `test_search_federated.py`,
`test_search_sweep.py`, `test_wisdom_corpus.py` — the file that
imports the tool module plus the search/wisdom organ suites.

| | before | after |
|---|---|---|
| collected | 100 | 100 |
| passed / failed / skipped | **100 / 0 / 0** | **100 / 0 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 100/0/0 confirms it.)

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.tools.federated_search` 5,
`nomorals.search.federated` 5, `nomorals.search.status` 5,
`nomorals.books.library` 5, `nomorals.wisdom.corpus` 5,
`nomorals.retrieval.spine` 3, `nomorals.tools` 4.
`MODULE_PINS`: 136.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `federated_search("cats", sources="web_tavily")` → honest skip
  (`sources_skipped: {'web_tavily': 'no API key configured ...'}`)
  — the `:44` leg still runs.
- `search_status()` → `web_backends` with `web_tavily` unconfigured
  and its key env names — the `:64` leg still runs.
- `retrieve("test query", mode="keyword")` → `{'query': 'test
  query', 'mode': 'keyword', 'notes': [], 'hits': []}` — the `:88`
  + `:94` legs still run (see the probe correction above).
- `retrieve("test query")` (hybrid default) → honest `CorpusError`
  on the empty semantic index — the `:94` leg still runs, raising
  rather than answering silently.
- The registry still loads `nomorals.tools.federated_search` by
  dotted name (`import_module(...).register is register`).
- Full probe script: `~/workspace/cap-sweep-scratch/s121/probes.py`
  (one probe correction, not a code issue — see above).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–120 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s121/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s121/tmp`.

- Exit code: **0**, single attempt, ~258 s (~4.3 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 88.8GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–120.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s121/doctor.log`.

## Leftovers

### Remaining violations: 29 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The tools/federated_search subgroup is 4/4 closed.
The remaining 24 L4 → L5 lines, grouped for the next slices (from
the after-list, measured — matches slice 120's grouping minus this
subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| `tools/power.py` | 3 | One organ (`power.config`/`jobs`/`monitor`) — same shape. |
| `agents.notifier` (from 2 importers) | 3 | `legal/tools.py` ×2 + `tools/identity_standalone.py` ×1 — one target organ from two importers. |
| `tools/ta.py` / `tools/visuals_standalone.py` / `community/economy_jobs.py` | 2 each | Small importer groups. |
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 3-line single-organ groups (`power`,
`agents.notifier`) — the same shape as this slice and slice 116 —
then the 2-line groups and the 12 singletons.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 29 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the federated_search pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)
- Pre-existing behaviour note (out of scope, not a layering issue):
  `retrieve_tool`'s try/except wraps the `Library`/`CanonCorpus`
  construction only, not the spine search — so a hybrid retrieve
  against an empty wisdom index raises `CorpusError` instead of
  returning the honest-notes shape. The raise is honest (not a
  silent answer), so this is a seam note for a later slice, not a
  defect introduced here.

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_tools_federated_search_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 135 → 136 (both mentions).
- `docs/CAPS_SWEEP_SLICE121.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s121/` —
  `upward_violations_before.txt` (33, base),
  `upward_violations_after.txt` (29),
  `neighbours_before.txt` / `neighbours_before.xml` (227: 223/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (228: 224/3/1),
  `owntests_before.txt` / `owntests_before.xml` (100, 0 failures),
  `owntests_after.txt` / `owntests_after.xml` (100, 0 failures),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin 33 -> 29, 0 added; B 4-module chain 33 -> 47,
  +18; C 3-organ chain 33 -> 38, +9; D1-D4 single-leg pins 33 ->
  37/34/36/40),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt` (one probe correction),
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_after.txt` / `layering_after.xml` (15 tests: 13/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `49fccd15` used for the fail-on-base
  check of the new test).
