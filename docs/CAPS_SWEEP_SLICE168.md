# Caps sweep — slice 168: tree-wide audit of patch sites on PEP 562 lazy constants

## What this slice did

Slice 166's freeze trap, followed up tree-wide. Slices 160–167
replaced import-time `_DEFAULT_DB` (and sibling) constants with lazy
PEP 562 module `__getattr__` values resolved via `nm_path`/`nm_home`
at access time, with reassignment still winning. The trap (slice 166):
`monkeypatch.setattr(mod, "_DEFAULT_DB", ...)` and manual
save/restore write the captured lazy value back as a permanent real
attribute in the module `__dict__`, freezing the constant for the
rest of the process — later tests in the same process then read the
frozen value instead of the lazy resolution. `mock.patch` /
`mock.patch.object` do NOT have this hazard (they check `__dict__`
and delete on exit, restoring laziness).

This slice audits EVERY patch site on EVERY lazy constant in the
tree, proves the hazard per freezing site with a probe, and converts
the freezing sites to `mock.patch.object` (the slice-166 shape,
assertions unchanged). The audit found exactly two freezing sites —
both in `tests/test_ten_packages_tier0.py::_tmp_dbs` on the legal
constants, the case slice 166 named — and both are converted here.
Five more sites on a lazy constant were already `mock.patch.object`
(slice 166) and are proven safe. Every other lazy constant (16 of
19 names) has zero patch sites. No production reassignment of any
lazy constant exists. No test was skipped, renamed, or had an
assertion changed; the one count change anywhere is the combined
run going from 3 failures to 1, because the two pin tests that the
freeze was breaking now pass.

Worktree `~/workspace/nomorals-2.0-gc-s168`, base `bb1f0675`
(slice 167 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap in slice 161, and the
note below: the first probe run resolved to the other checkout and
was discarded). `TMPDIR=~/workspace/cap-sweep-scratch/s168/tmp`.
All probes used a sacrificial `HOME` plus isolated `NM_HOME`s so no
probe touches the real home. The organ pytest runs ran with the
real environment, as in slices 160–167 — see "Real-home note".

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` through
   `docs/CAPS_SWEEP_SLICE167.md`, then enumerated every module
   `__getattr__` in `nomorals/` (32 sites) and classified each:
   lazy constant vs lazy import vs class-level instance fallback.
2. For every lazy constant, searched the test tree and `nomorals/`
   itself for ALL patch mechanisms: `monkeypatch.setattr` (all 2,652
   lines, plus the `mp.` alias form), `mock.patch` /
   `mock.patch.object` (string and object forms, including variable
   attribute names), plain assignment (`mod.X = ...`), manual
   save/restore, bare `setattr(mod, "X", ...)` calls, `mocker.patch`,
   `del` on the names, and patching of the lazy helper functions
   (`_default_db_path`, `_default_vault_dir`,
   `_default_knowledge_dir`, `nm_path` itself).
3. Proved the hazard per freezing site with a minimal probe in one
   process (freeze before, laziness restored after), and proved the
   non-hazard classifications (plain function / plain imported
   function) the same way.
4. Converted the two freezing sites to `mock.patch.object`, same
   target, same replacement value, same fixture scope.
5. Re-ran the probe (clean-process `mock.patch`-only proof), the
   touched file, the combined proof run (converted file + pin tests
   in one process), the legal organ set, the standard 9-file
   neighbour set, the `test_mongo_p5.py` seam lane, ruff, the census
   regen, and doctor.

## Lazy-constant inventory — every PEP 562 lazy constant in the tree

Built from the `__getattr__` definitions in `nomorals/`, not from
the brief's list. 15 modules, 19 names. All resolve via the seam
(`nm_path`/`nm_home`) at access time except the two `outline.py`
names, which resolve via `limits.*`.

| # | Module | Constant | Lazy resolver |
|---|---|---|---|
| 1 | `nomorals/books/outline.py:34` | `MAX_ORGANIC_CHAPTERS` | `limits.organic_chapters()` |
| 2 | `nomorals/books/outline.py:34` | `MAX_ORGANIC_WORDS` | `limits.organic_words()` |
| 3 | `nomorals/commerce/price_history.py:109` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("commerce", "price_history.db")` |
| 4 | `nomorals/health/challenges.py:53` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("health", "challenges.db")` |
| 5 | `nomorals/legal/portfolio.py:80` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("legal", "portfolio.db")` |
| 6 | `nomorals/legal/regulatory.py:82` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("legal", "regulatory.db")` |
| 7 | `nomorals/marketing/competitor.py:57` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("marketing", "competitor.db")` |
| 8 | `nomorals/marketing/guardrails.py:68` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("marketing", "guardrails.db")` |
| 9 | `nomorals/matching/batches.py:260` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("matching", "batches.db")` |
| 10 | `nomorals/matching/questionnaire.py:150` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("matching", "questionnaire.db")` |
| 11 | `nomorals/social/profiles.py:105` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("social", "profiles.db")` |
| 12 | `nomorals/social/voice_notes.py:99` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("social", "voice_notes.db")` |
| 13 | `nomorals/social/voice_notes.py:99` | `_DEFAULT_VAULT` | `_default_vault_dir()` → `nm_path("social", "voice_notes")` |
| 14 | `nomorals/travel/itinerary.py:93` | `TRIP_DB` | `_default_db_path()` → `nm_path("travel", "trips.db")` |
| 15 | `nomorals/travel/itinerary.py:93` | `TRIP_VAULT_DIR` | `_default_vault_dir()` → `nm_path("travel", "vault")` |
| 16 | `nomorals/travel/watchers.py:96` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("travel", "watches.db")` |
| 17 | `nomorals/travel/whitelabel.py:96` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("travel", "clients.db")` |
| 18 | `nomorals/travel/whitelabel.py:96` | `_KNOWLEDGE_DIR` | `_default_knowledge_dir()` → `nm_path("travel", "knowledge")` |
| 19 | `nomorals/triggers/saved_search.py:76` | `_DEFAULT_DB` | `_default_db_path()` → `nm_path("triggers", "saved_search.db")` |

### Classification of all 32 `__getattr__` sites in `nomorals/`

How each site was classified: by reading its body — a site is a
**lazy constant** iff its `__getattr__` returns a computed *value*
for a fixed name (a path via the seam, or a limit); a **lazy
import** iff it imports and returns a class/module for the name; a
**class-level fallback** iff it is `def __getattr__(self, ...)`
inside a class (instance attribute fallback, not PEP 562 at all).

- **Lazy constants (15 files, 19 names):** the inventory above.
- **Lazy imports (11 files):** `console/__init__.py:106`
  (`GodConsole`/`EventBuffer`/`InputLine`, cached into `globals`),
  `craft/__init__.py:146` (`CraftGraph*`), `integrations/__init__.py:132`
  (heavy integrations), `media/__init__.py:50` (subpackages),
  `media/contentops/publish/__init__.py:170`
  (`YouTubePublisher`/`TikTokPublisher`),
  `media/imggen/__init__.py:73` (`ImageDocument`/`MaskRef`),
  `media_edit/__init__.py:107` (re-raises the stored cv ImportError),
  `music/__init__.py:108`, `scheduler/__init__.py:69`,
  `voice/vits/__init__.py:28` (torch half),
  `voice/vits/moji/__init__.py:15` (`TorchMoji`). Bounded check: no
  `monkeypatch.setattr` site in the tree targets any name served by
  these `__getattr__`s — the hits on those packages are submodule
  attributes (`nomorals.media.imggen.TORCH_AVAILABLE`,
  `nomorals.media_edit.comfy.*`, `nomorals.music.mylist.preview_for`,
  `nomorals.media.playback.PlaybackEngine`), real attributes of
  submodules, not lazy-import names. Out of this slice's scope (not
  constants), recorded here so the check is not re-done blind.
- **Class-level instance fallback (6 files, not module PEP 562):**
  `agents/context.py:553`, `browser/shared_tab.py:432`,
  `cognition/ledger_ext.py:377`, `media/downloader.py:4029`,
  `storage/db.py:1999`, `tools/finance.py:101` — all
  `def __getattr__(self, ...)` inside a class.

### Near-misses checked and excluded (not lazy constants)

- `nomorals/audio/fingerprint.py:737` `_DEFAULT_DB = ""` — a plain
  module constant (empty-string sentinel), no `__getattr__` in the
  module; no test patches it.
- `nomorals/planning/graph.py` `_default_db_path()` — a plain helper
  function, no module constant, no `__getattr__`; its two
  `mock.patch` sites are safe (see below).
- `nomorals/media/explore/engine.py:316` `_DEFAULT_STORE = None` —
  a plain `None` sentinel, no `__getattr__`; the ws4
  `monkeypatch.setattr(engine_mod, "_DEFAULT_STORE", ...)` sites
  restore the original value correctly. Not a lazy constant.

## Patch-site audit table

Every site that patches a lazy constant, a lazy helper, or a
non-lazy name on a lazy-constant module. Grep evidence files in
scratch: `lazy_names_tests.txt` (all 53 lines in `tests/` mentioning
a lazy-constant name), `monkeypatch_all.txt` (all 2,652
`monkeypatch.setattr` lines), `monkeypatch_lazy_modules.txt`,
`helpers_tests.txt`, `patch_string.txt`, `plain_assign_tests.txt`,
`plain_assign_prod.txt`, `mp_var_attr3.txt`, `patchobj_var.txt`,
`setattr_call.txt`, `setattr_prod.txt`, `setattr_modtarget.txt`.

### A. Sites on lazy constants — the audit proper (7 sites)

| File:line | Mechanism | Target | Verdict |
|---|---|---|---|
| `tests/test_ten_packages_tier0.py:65` (`_tmp_dbs` fixture) | `monkeypatch.setattr(portfolio, "_DEFAULT_DB", tmp)` | `legal/portfolio._DEFAULT_DB` | **FREEZES — converted** (probe Case 1) |
| `tests/test_ten_packages_tier0.py:66` (`_tmp_dbs` fixture) | `monkeypatch.setattr(regulatory, "_DEFAULT_DB", tmp)` | `legal/regulatory._DEFAULT_DB` | **FREEZES — converted** (probe Case 1; same probe as :65, one mechanism on the same shape — see probe note) |
| `tests/test_whitelabel.py:48` (`test_knowledge_isolation`) | `mock.patch.object(wl, "_KNOWLEDGE_DIR", tmp)` | `travel/whitelabel._KNOWLEDGE_DIR` | **SAFE — already converted in slice 166** |
| `tests/test_whitelabel.py:61` (`test_answer_no_corpus`) | `mock.patch.object(wl, "_KNOWLEDGE_DIR", tmp)` | `travel/whitelabel._KNOWLEDGE_DIR` | **SAFE — already converted in slice 166** |
| `tests/test_travel_whitelabel_failures.py:115` (`test_221_list_knowledge_corrupt_is_empty`) | `mock.patch.object(W, "_KNOWLEDGE_DIR", tmp)` | `travel/whitelabel._KNOWLEDGE_DIR` | **SAFE — already converted in slice 166** |
| `tests/test_travel_whitelabel_failures.py:131` (`test_252_toc_write_failure_still_returns_true`) | `mock.patch.object(W, "_KNOWLEDGE_DIR", tmp)` | `travel/whitelabel._KNOWLEDGE_DIR` | **SAFE — already converted in slice 166** |
| `tests/test_travel_whitelabel_failures.py:159` (`test_267_answer_failure_is_ungrounded`) | `mock.patch.object(W, "_KNOWLEDGE_DIR", tmp)` | `travel/whitelabel._KNOWLEDGE_DIR` | **SAFE — already converted in slice 166** |

16 of the 19 lazy-constant names have **zero** patch sites:
`MAX_ORGANIC_CHAPTERS`, `MAX_ORGANIC_WORDS`, commerce
`_DEFAULT_DB`, health `_DEFAULT_DB`, marketing competitor +
guardrails `_DEFAULT_DB`s, matching batches + questionnaire
`_DEFAULT_DB`s, social profiles `_DEFAULT_DB`, voice_notes
`_DEFAULT_DB` + `_DEFAULT_VAULT`, itinerary `TRIP_DB` +
`TRIP_VAULT_DIR`, watchers `_DEFAULT_DB`, whitelabel `_DEFAULT_DB`,
triggers `_DEFAULT_DB`. (The `outline.py` names are only *read* in
`tests/test_books_limits.py:154-159`; reads do not freeze.)

### B. Sites on the lazy helpers / the seam (2 sites, both safe)

| File:line | Mechanism | Target | Verdict |
|---|---|---|---|
| `tests/test_planning_p9.py:772, 789` | `mock.patch("nomorals.planning.graph._default_db_path", ...)` | `planning/graph._default_db_path` (plain function; that module has no lazy constant) | **SAFE** — `mock.patch` restores the original function; nothing lazy to freeze |
| `tests/test_social_failures.py:371` | `monkeypatch.setattr(leads_mod, "nm_path", _no_home, raising=False)` | the imported seam function on `social/leads` (a plain imported attribute; `leads.py` has no lazy constant) | **SAFE** — monkeypatch restores the original function (probe Case 5); patching the seam changes what the call-time `_default_db()` returns during the test only |

No `mock.patch` (string or object form) targets `nm_path` /
`nm_home` in `nomorals/core/paths.py` itself, and no `mocker.patch`
targets any lazy name.

### C. Sites on non-lazy names on lazy-constant modules (all safe)

`monkeypatch.setattr` on a plain attribute restores the original
value — there is no laziness to freeze. Each was checked to be a
real attribute (function / class / plain constant), not a name
served by the module's `__getattr__`:

- `tests/test_agents_orchestration_loop_failures.py:108, 114`,
  `tests/test_imggen_failures.py:121`,
  `tests/test_research_pipeline_failures.py:106, 113, 116, 118` —
  `profiles.get_profile_kind` / `profile_value` (plain functions).
- `tests/test_caps_slice24.py:678` — `watchers.HISTORY_CAP`
  (plain constant; `watchers.__getattr__` serves only `_DEFAULT_DB`).
- `tests/test_caps_slice26.py:601` — `guardrails._MAX_RECENT`
  (plain constant; `guardrails.__getattr__` serves only `_DEFAULT_DB`).
- `tests/test_legal_failures.py:385, 403, 650` —
  `portfolio_mod._to_ts` / `review_contract` / `ContractPortfolio`
  (plain function / function / class).
- `tests/test_travel_whitelabel_failures.py:156, 166, 179` —
  `W.client_knowledge` (plain function, ×2) and
  `W.TravelClientStore` (plain class).
- `tests/test_books_outline_failures.py` (several) —
  `om.brain_for` / `om.json` (plain attributes of `books/outline`;
  its `__getattr__` serves only the two `MAX_ORGANIC_*` names).

### D. Mechanisms with zero hits on any lazy constant

- Manual save/restore (`orig = mod.X; mod.X = tmp; ...; mod.X = orig`):
  **none remaining** — slice 166 converted the only ones
  (the two `test_whitelabel.py` sites). Probe Case 3 proves the
  mechanism still freezes, so the zero is a real finding, not a
  gap in the search.
- Plain assignment (`mod.X = ...`) on a lazy constant, in `tests/`
  or in `nomorals/`: **none** (the only matches are `==`
  comparisons in pin tests).
- Bare `setattr(mod, "X", ...)` calls targeting a lazy module:
  **none** (all `setattr(` calls in `tests/`/`nomorals/` target
  stub/ctx/args/dataclass objects, never a module).
- `monkeypatch.setattr` with the attribute name in a variable, on a
  lazy module: **none** (the 3 variable-attribute hits are media
  resolvers: `test_caps_slice29.py:560`,
  `test_media_resolver_failures.py:506`,
  `test_play_wrong_artist.py:293`).
- `mock.patch.object` with the attribute name in a variable, on a
  lazy module: **none** (the hits are the fonts module and music
  resolvers; `mock.patch` is safe regardless).
- `del` on a lazy constant: **none**.
- Patching the `outline.py` resolvers (`limits.organic_chapters` /
  `organic_words`): **none** in tests (only status-dict reads in
  `tests/test_books_surfaces.py`).

### E. Production code (`nomorals/`) — no reassignment of any lazy constant

- No `mod.<lazy-name> = ...` anywhere in `nomorals/`
  (`plain_assign_prod.txt` is empty).
- No `__dict__[...]` / `globals()[...]` assignment in any of the 15
  lazy-constant modules (`dictassign.txt` is empty).
- No `monkeypatch.setattr` / `delattr` in `nomorals/` at all — the
  only mentions of `monkeypatch` in production are the two
  docstring warnings stating the rule
  (`travel/whitelabel.py:86`, `triggers/saved_search.py:66`).
- No `setattr(...)` call in `nomorals/` targets a module object
  (all targets are config/dataclass/context/instance objects).

## Probe evidence

`~/workspace/cap-sweep-scratch/s168/probe_freeze.py`
(`probe_freeze_before.txt`) and `probe_after.py`
(`probe_after.txt`). Sacrificial `HOME`, `NM_HOME=A` then `NM_HOME=B`.
Guard: both probes abort unless `nomorals.__file__` is the worktree
copy.

### Editable-install trap (caught live)

The first probe run resolved `nomorals` to
`/home/hatch/workspace/nomorals-2.0/nomorals/__init__.py` — the
shared venv's editable install pointing at the other checkout —
because the script was run from the scratch dir (so `sys.path[0]`
was scratch, not the worktree) and `PYTHONPATH=~/...` with a tilde
did not take effect as written. That run was discarded, nothing
from it is reported. All probe/pytest runs after that used an
absolute `PYTHONPATH=/home/hatch/workspace/nomorals-2.0-gc-s168`
plus a `nomorals.__file__` guard at the top of every run
(`run_pytest.sh` asserts it before invoking pytest).

### Freeze probe (before conversion) — the trap, per mechanism

| Case | Mechanism | After teardown, `NM_HOME=B` | Verdict |
|---|---|---|---|
| 1 | `MonkeyPatch().setattr(portfolio, "_DEFAULT_DB", tmp)` + `undo()` (the `_tmp_dbs` mechanism, replicated exactly) | `portfolio._DEFAULT_DB` = `<A>/legal/portfolio.db` (the lazy value captured at `NM_HOME=A`), `"_DEFAULT_DB" in portfolio.__dict__` = True; same for `regulatory` (`<A>/legal/regulatory.db`) | **FROZEN: True** — the undo writes the captured lazy value back as a real attribute; `NM_HOME=B` is ignored |
| 2 | `mock.patch.object` on the same constants, in the *same* process after Case 1 | Still the Case-1 frozen value, `in __dict__` True | Expected: mock.patch deletes only its own override; it cannot un-freeze a freeze Case 1 already made. The clean proof is `probe_after.py` |
| 3 | Manual save/restore on `wl._KNOWLEDGE_DIR` (`orig = wl._KNOWLEDGE_DIR; wl._KNOWLEDGE_DIR = tmp; finally: wl._KNOWLEDGE_DIR = orig`) | `<A>/travel/knowledge`, `in __dict__` True | **FROZEN: True** (the slice-166 mechanism; no live site remains) |
| 4 | `monkeypatch.setattr(flashcards, "notebooks_dir", lambda: tmp)` + `undo()` | `flashcards.notebooks_dir is <original function>` True, `in __dict__` True | **NOT a hazard — proven**: `notebooks_dir` is a plain `def` (`flashcards.py:309`, `Path.home() / ".nomorals" / "learn" / "notebooks"` at call time), no `__getattr__` in the module; monkeypatch restores the original function object |
| 5 | `monkeypatch.setattr(leads_mod, "nm_path", fake, raising=False)` + `undo()` | `leads.nm_path is <original>` True | **NOT a hazard — proven**: plain imported function, restores correctly |

Baseline laziness held in both probes before any patch
(`BASELINE-LAZY: True`).

### Clean-process `mock.patch`-only proof (`probe_after.py`)

Fresh process, no monkeypatch/save-restore ever applied:
`mock.patch.object` on `portfolio._DEFAULT_DB`,
`regulatory._DEFAULT_DB` and `wl._KNOWLEDGE_DIR` wins inside the
patch, and after exit, with `NM_HOME=B`, all three read the `B`
paths and are absent from their modules' `__dict__` —
**LAZY-RESTORED: True**. This is the mechanism the converted
`_tmp_dbs` fixture uses.

### Combined-run proof (the exact failure the trap causes)

Before conversion, `test_ten_packages_tier0.py` + the two slice-160
pin tests in one process (`combined_before.txt`, 30 collected):
both pins FAIL — `portfolio._DEFAULT_DB` reads
`/home/hatch/.nomorals/legal/portfolio.db` (the real home, the
value frozen by `_tmp_dbs` teardown) instead of the test's isolated
`<tmp>/nmhome/legal/portfolio.db`, and likewise regulatory
(`test_portfolio.py:229`, `test_legal_standalone.py:299`). After
conversion (`combined_after.txt`, 30 collected): both pins PASS —
the only failure left is the pre-existing quiz one below.

## What changed

| File | Change |
|---|---|
| `tests/test_ten_packages_tier0.py` | `_tmp_dbs` fixture: the two `monkeypatch.setattr` lines on the legal lazy `_DEFAULT_DB`s become a parenthesised `with (mock.patch.object(portfolio, "_DEFAULT_DB", ...), mock.patch.object(regulatory, "_DEFAULT_DB", ...)):` block; `from unittest import mock` added. Same targets, same replacement values, same fixture scope — the `mock.patch.object` contexts are entered before the `yield` and exit on fixture teardown, so the tmp isolation is preserved exactly. The `monkeypatch.setattr(flashcards, "notebooks_dir", ...)` line is UNCHANGED (proven not a hazard, probe Case 4). The fixture docstring now states the `mock.patch`-only rule for the lazy constants. No assertion changed, no test skipped or renamed. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,243 → **53,243** (unchanged, no test added or removed), total lines 2,260,337 → **2,260,348** (+11 measured; raw diff +16/−4 in the one test file, one added line blank), `nomorals/` lines 1,471,796 → **1,471,796** (unchanged); files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice168`. |
| `docs/CAPS_SWEEP_SLICE168.md` | This doc. |

No production code was touched. No `.py` file was added or removed
between regen and commit.

## Before / after

### Touched file — `tests/test_ten_packages_tier0.py`

| | before | after |
|---|---|---|
| collected | 28 | 28 |
| passed / failed / skipped | 27 / 1 / 0 | **27 / 1 / 0 — identical** |
| failure | `test_learn_quiz_formats_real_but_start_honest` | same |

The 1 failure is pre-existing at base, unrelated to the freeze
trap: it fails alone too (`tier0_quiz_alone.txt`), because the quiz
start message changed upstream — the test expects `"not available"`
but the drive now returns `"no bank questions for JAMB Physics yet
— the seed bank covers JAMB + WAEC × Mathematics + English
(/learn quiz bank). Nothing fabricated."` It does not use `_tmp_dbs`
and its outcome is unchanged by the conversion. Left as-is: it is
not a freeze-trap consequence, and this slice changes only patch
sites.

### Combined proof run — tier0 + the two legal pin tests, one process

| | before | after |
|---|---|---|
| collected | 30 | 30 |
| passed / failed / skipped | 27 / 3 / 0 | **29 / 1 / 0** |
| failures | quiz (pre-existing) + `test_portfolio.py::test_default_db_honours_nm_home` + `test_legal_standalone.py::test_regulatory_default_db_honours_nm_home` (both frozen) | **quiz only — both pins pass** |

The count change is the finding itself: un-freezing the constants
lets the pins read the isolated `NM_HOME` again.

### Legal organ tests (10 files, slice-160 list)

`test_legal_aid.py`, `test_legal_aid_failures.py`,
`test_legal_contracts_failures.py`, `test_legal_failures.py`,
`test_legal_regulatory_failures.py`, `test_legal_research.py`,
`test_legal_research_failures.py`, `test_legal_standalone.py`,
`test_legal_sweep.py`, `test_portfolio.py`.

| | before | after |
|---|---|---|
| collected | 290 | 290 |
| passed / failed / skipped | 290 / 0 / 0 | **290 / 0 / 0 — identical** |

### Neighbours — standard 9-file set (249 tests, slice 160 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 248 / 0 / 1 | **248 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (http_403) | same |

Note: the first `neighbours_before` run was killed mid-run by a
runtime restart (partial `neighbours_before.txt`, 28 bytes, no xml).
Per the slice brief it was re-run WHOLE from scratch and the
re-run is what is reported above; no partial run is reported as
complete.

### Seam lane — `test_mongo_p5.py` (after only)

| | after |
|---|---|
| collected | 478 |
| passed / failed / skipped | **10 / 0 / 468** |

Identical to slice 167's before/after numbers (10/0/468). No
before run was done in this slice: the conversion touches no
production code and no seam code (one test fixture only), so a
before run would have measured the same file; the after run
confirms the lane is unmoved.

### Ruff on the touched file

Base blob via `git show bb1f0675:...` piped through ruff with the
repo config (slice-161/162/163/164/165/166/167 lesson) vs the
after file:

- Before (base blob): **1 error** (I001 — the function-local
  import block in `_tmp_dbs` is unsorted, pre-existing).
- After: **1 error — identical set** (same I001, same lines, only
  shifted by the docstring growth). No finding touches any changed
  line, and the new top-level `from unittest import mock` import is
  clean. Nothing was fixed or introduced.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s168/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s168/tmp`.

- Exit code: **0**, single attempt, ~435 s (~7.3 min, 02:16:40 →
  02:23:55 UTC), captured directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 72.7GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–167. The 8 ✗ are all "not provisioned/installed
  on this machine yet — provisions on demand" items (php-web,
  temurin-jdk, ghidra-headless, unblob, binwalk, tshark, frida,
  gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s168/doctor.log`.

## Real-home note

Every probe ran with a sacrificial `HOME` plus isolated `NM_HOME`s
and touched nothing under the real home. The organ pytest runs ran
with the real environment, as in slices 160–167, and one real-home
file moved: `~/.nomorals/legal/portfolio.db` mtime Dec 19 02:09
(during this slice's runs), size unchanged at 32768 bytes;
`regulatory.db` untouched (Dec 12 07:44). No content snapshot was
taken before the runs, so row-level identity cannot be asserted
from here — but the touching shape is pre-existing, not introduced
by this conversion: some legal-organ test constructs a bare store
with `NM_HOME` unset (the same shape as slice 167's
`test_scheduler_unification` triggers note), while the converted
`_tmp_dbs` tests themselves write only to tmp paths. The combined
-before failure mode also shows the frozen value was the real-home
path — the pins were *reading* it, which is the trap this slice
removes.

## Census regen

Run after this doc was written (`regen_census.py`, slice-142
one-step, `regen.txt`): test functions 53,243 (unchanged — no test
added or removed), total lines 2,260,337 → **2,260,348** (+11;
raw diff +16/−4 in the one test file, one added line blank),
`nomorals/` lines 1,471,796 (unchanged); files unchanged (2,555 test
files, 5,862 files, 3,280 `nomorals/` files). Pasted into `README.md`
(3 spots) and `docs/SUITE_RUNTIME.md` (date/branch → 2026-12-18
`feat/games-classes-improve-slice168`) in the same commit, and
`tests/test_stale_numbers.py` passes 7/7 after regen (see below).
No `.py` file was added or removed between regen and commit.

## Leftovers

- The audit is complete for the lazy constants that exist now: 2
  freezing sites found, both converted; 5 safe `mock.patch.object`
  sites; 16 names with zero patch sites; zero production
  reassignments. The remaining risk is *future* patch sites: the
  rule is now stated in three places — the `_default_db_path()` /
  `_default_knowledge_dir()` docstrings (slices 160–167), the
  `_tmp_dbs` fixture docstring (this slice) — but a new
  `monkeypatch.setattr` on any lazy constant would silently re-freeze
  it. A guard test (a pin that fails if a lazy constant is a real
  `__dict__` attribute after a patch-site sweep) would make the
  audit self-enforcing; it is a follow-up, not this slice's defect.
- `tests/test_ten_packages_tier0.py::test_learn_quiz_formats_real_but_start_honest`
  fails at base (quiz start message changed; expects `"not
  available"`, drive returns the seed-bank message) — pre-existing,
  unrelated, untouched.
- `~/.nomorals/legal/portfolio.db` mtime moved during this slice's
  organ runs (see "Real-home note") — pre-existing bare-store
  shape, left as-is.
- The lazy-import `__getattr__`s (11 files) have no patch site on
  any served name today, but the same freeze mechanism would apply
  to a `monkeypatch.setattr` on one (e.g. `GodConsole`): the audit
  covered them only by the bounded scan above, not by a probe.
  If a lazy-import name ever gains a patch site, it needs the same
  `mock.patch` treatment.
- `test_stale_numbers.py` is green after this slice's regen (7/7,
  `stale_after.txt`); the next slice that moves a census number must
  regen again with the same one-step command.

## Files changed

- `tests/test_ten_packages_tier0.py` — `_tmp_dbs` fixture: 2 patch
  sites converted from `monkeypatch.setattr` to `mock.patch.object`;
  `from unittest import mock` added; fixture docstring states the
  rule.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen: total lines
  2,260,337 → **2,260,348** (+11), test functions 53,243 unchanged,
  `nomorals/` lines unchanged; date/branch → 2026-12-18
  `feat/games-classes-improve-slice168`.
- `docs/CAPS_SWEEP_SLICE168.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s168/` —
  `probe_freeze.py` / `probe_freeze_before.txt` (freeze proof per
  mechanism; includes the discarded first run that resolved to the
  other checkout — the guard caught it),
  `probe_after.py` / `probe_after.txt` (clean-process
  `mock.patch`-only proof, LAZY-RESTORED: True),
  `run_pytest.sh` (guard + pytest runner used for every run),
  `lazy_names_tests.txt` (53 lines),
  `monkeypatch_all.txt` (2,652 lines),
  `monkeypatch_lazy_modules.txt`, `mp_alias.txt`, `mp_var_attr.txt`,
  `mp_var_attr3.txt`, `mp_nmpath.txt`, `helpers_tests.txt`,
  `helpers_prod.txt`, `patch_string.txt`, `patch_lazy_mod_strings.txt`,
  `patch_nmpath.txt`, `patch_corepaths.txt`, `patchobj_var.txt`,
  `plain_assign_tests.txt`, `plain_assign_prod.txt`,
  `setattr_call.txt`, `setattr_prod.txt`, `setattr_modtarget.txt`,
  `del_lazy.txt` (empty), `dictassign.txt` (empty),
  `mp_prod.txt`, `mp_prod_setattr.txt` (empty),
  `mocker_lazy.txt` (empty), `organic_tests.txt`,
  `tier0_before.txt` / `.xml` (28: 27/1/0),
  `tier0_quiz_alone.txt` / `.xml` (pre-existing failure, alone),
  `tier0_after.txt` / `.xml` (28: 27/1/0),
  `combined_before.txt` / `.xml` (30: 27/3 — both pins frozen),
  `combined_after.txt` / `.xml` (30: 29/1 — both pins pass),
  `legal_before.txt` / `.xml` (290: 290/0/0),
  `legal_after.txt` / `.xml` (290: 290/0/0),
  `neighbours_before.txt` / `.xml` (249: 248/0/1 — re-run whole
  after a runtime restart killed the first attempt),
  `neighbours_after.txt` / `.xml` (249: 248/0/1),
  `mongo_after.txt` / `.xml` (478: 10/0/468),
  `ruff_base_stdin.txt` (base blob: 1 error),
  `ruff_after.txt` (after: 1 error, identical),
  `stale_after.txt` / `.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~435 s, single attempt),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome` + `nmhome_probe` (sacrificial probe homes),
  `tmp/` (pytest TMPDIR).
