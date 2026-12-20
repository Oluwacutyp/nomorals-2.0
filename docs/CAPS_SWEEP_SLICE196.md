# Caps sweep — slice 196: the remaining tools/ home fallbacks honour NM_HOME

## What this slice did

The queue named the remaining `NOMORALS_HOME` / `~/.nomorals` /
`Path.home()` fallbacks in `nomorals/tools/` (including
`tools/health_standalone.py`). The census covered the whole package
(246 `.py` files): **14 genuine NM_HOME-ignoring home resolutions**
in 13 files, all fixed in this slice — ten call-time defaults of the
slice-194/195 shape (resolve through `nomorals/core/paths.py` at call
time) plus the four `*_standalone` tools' `_home_of`, which read only
the legacy `NOMORALS_HOME` env name and never `NM_HOME`. One existing
test was re-pinned at the same strength (`test_layering.py`'s devon_os
composition pin — its snapshots leg froze the old HOME-only default).
Ten new pin tests; no new lazy constant was needed (every fixed site
is a call-time default), so the slice-169 lazy-constants guard
inventory (22 names / 17 modules) is unchanged and still green.
`health_standalone.py` turned out to have no home fallback at all
(59 lines, a thin wrapper). No other queue item was touched.

Worktree `~/workspace/nomorals-2.0-gc-s196`, base `f4129364` (slice
195 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s196/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after and are restored (see
Real-home note below).

## Method

1. Read `docs/CAPS_SWEEP_SLICE194.md` and
   `docs/CAPS_SWEEP_SLICE195.md` and followed the home-seam fix
   shape, then censused the whole `nomorals/tools/` package for
   `NOMORALS_HOME`, `~/.nomorals`, `Path.home()`, `expanduser`,
   and `NM_HOME` reads, with callers for each genuine site.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the modules fresh and drive every default path with the
   real collaborators (real `Database`, real `ProxyStore`,
   real `UnionCatalog` export, fake HTTP client for imagedb).
3. Wrote the pin tests FIRST (one new test file, 10 pins) and
   proved they FAIL on pristine base (`git archive f4129364`,
   `base-wt/`, only the new test file copied in).
4. Fixed production at the cause, re-ran the probe (before/after
   + NM_HOME-unset tail), the pins, the neighbour tests for every
   touched file (3× plain + 1× isolated, before and after), the
   commerce organ tests, the standard 9-file neighbour set, ruff,
   the census regen, and doctor.

## Census — every home-path site in tools/

### Fixed — call-time defaults (10 sites, 9 files, one mechanism)

All ten were function-body defaults evaluated at call time, so the
fix is `nm_home()` / `nm_path(...)` in place of the frozen literal
at each site, with `from ..core.paths import …` at module top.
Unset defaults are byte-identical to the old paths in every case
(no deliberate move anywhere in this slice).

| Site | Before (base) | Callers | Verdict |
|---|---|---|---|
| `tools/devon_os.py:54` `_snapshot_manager()` → `Path.home() / ".nomorals"` | Snapshot home + `nomorals.db` ignore `NM_HOME` | The `devon_os` tool's snapshots/snapshot actions, via `devon_os_sync` | **FROZEN — fixed** (`nm_home()`). Unset default byte-identical. One existing test re-pinned (see below). |
| `tools/filesystem.py:178` `safe_media_path()` allowlist root → `Path(os.path.expanduser("~/.nomorals")).resolve()` | Inbound media under an isolated NM_HOME was rejected (fell through to `safe_path` → `ValidationError`); media under the real home was allowed | Tools consuming inbound chat media (transcribe, vision) via `safe_media_path` | **FROZEN — fixed** (`nm_home().resolve()`). The allowlist moves with NM_HOME: with NM_HOME set, only NM_HOME media is allowlisted (the after-probe proves the flip both ways). Unset default byte-identical. |
| `tools/imagedb.py:804-806` `_resolve_image()` → `settings.home` fallback literal `"~/.nomorals"` | A URL download with no settings landed its inbound file under the real home (`media/inbound/`) | `_resolve_image` (URL leg) | **FROZEN — fixed** (`str(nm_home())` as the getattr default). Unset default byte-identical. |
| `tools/native/loader.py:31` `_candidates()` and `:40` `_build_out()` → `Path(os.path.expanduser("~/.nomorals/cache"))` | The nmhash `.so` cache ignored `NM_HOME` | `_load()` (native hash fast path) | **FROZEN — fixed** (both sites, `nm_path("cache")`). Unset default byte-identical. |
| `tools/proxylab.py:1690-1691` `ProxyLab.__init__` → `settings.home` fallback literal `"~/.nomorals"` | A context without settings put the proxy pool (`proxies/`) under the real home | `ProxyLab` construction (proxy tool family) | **FROZEN — fixed** (`str(nm_home())` in both branches). Unset default byte-identical. |
| `tools/regex_lab.py:2186` `_default_home(home)` → `Path.home() / ".nomorals"` | The no-path `RegexLabStore` landed at `~/.nomorals/data/regex_sessions.json` regardless of NM_HOME | `RegexLabStore.__init__` (no-path) | **FROZEN — fixed** (`nm_home()`). Unset default byte-identical. |
| `tools/smarthome.py:73` `_build_integration()` → `os.path.expanduser("~/.nomorals")` + `"smarthome.db"` | The smart-home DB ignored `NM_HOME` (the deals/price-history shape) | Only via `_get_integration()` (the smarthome tool, when no DB was injected via `init_smarthome`) | **FROZEN — fixed** (`str(nm_home())`). Unset default byte-identical. |
| `tools/trace_view.py:867` `write_trace_page()` → `Path.home() / ".nomorals" / "traces"` | Trace pages ignored `NM_HOME` | `write_trace_page` callers (trace CLI/show-html, replay) | **FROZEN — fixed** (`nm_path("traces")`). Unset default byte-identical. |
| `tools/union_catalog.py:122` export action → `Path.home() / ".nomorals"` when `_home_of(context)` is None | The no-path export landed at `~/.nomorals/data/union_catalog.jsonl` | The `union_catalog` tool's export action (no path, no settings home) | **FROZEN — fixed** (`nm_home()`). Unset default byte-identical. |

### Fixed — legacy env name (4 sites, 4 files, one mechanism)

| Site | Before (base) | Callers | Verdict |
|---|---|---|---|
| `tools/commitments_standalone.py:116`, `tools/decisions_standalone.py:40`, `tools/focus_standalone.py:41`, `tools/planning_standalone.py:43` — `_home_of()` env leg → `os.environ.get("NOMORALS_HOME")` only | With NM_HOME set and no params/settings, `_home_of` returned `None` and the tool raised "needs a home" — NM_HOME was never consulted | The four standalone tools (`commitments`/`decisions`/`focus`/`planning`), when no params.home/root and no settings home | **FROZEN — fixed** (`os.environ.get("NOMORALS_HOME") or os.environ.get("NM_HOME")`). Legacy name still wins when set (matching `health/form.py:980`); the no-home contract is unchanged — with neither env set `_home_of` still returns `None` and the tool still raises. No `~/.nomorals` fallback is added. |

### Already honours NM_HOME — no fix

These read `NM_HOME` (or the seam) before falling back to
`~/.nomorals`, so the fallback is already `nm_home()`'s default:

| Site | Shape |
|---|---|
| `tools/craftfonts.py:46-49` `_home()` | `params.home` → `NM_HOME` → `Path.home() / ".nomorals"` |
| `tools/craftlauncher.py:65-68` `_home()` | Same shape as craftfonts |
| `tools/hub_server.py:42` | `os.environ.get("NM_HOME") or Path.home() / ".nomorals"` |
| `tools/mesh.py:41` | Same shape as hub_server |
| `tools/mcp_client.py:1623-1624` | `os.environ.get("NM_HOME") or os.path.expanduser("~/.nomorals")` |
| `tools/mcp_oauth.py:88` | Same shape as mcp_client |
| `tools/ta.py:72-73` | `os.environ.get("NM_HOME") or "~/.nomorals"` |
| `tools/registry.py:2659-2661` | `os.environ.get("NM_HOME") or "~/.nomorals"` (cache path) |
| `tools/models_provision.py:304` | Already `nm_path("ACE-Step-1.5")` |

### Leftovers — classified, not fixed

| Site | Classification | Fix shape for a later slice |
|---|---|---|
| `tools/sandbox_code.py:41` `SANDBOX_ROOT = Path(os.environ.get("NM_SANDBOX_ROOT", str(Path.home() / ".nomorals" / "sandbox")))` | **Import-time constant** — the only import-time home default in the package. Used at `:82` (default session path) and `:155` (`CodeInterpreter.__init__` default root); exported in `__all__`, no other module imports it. NM_SANDBOX_ROOT already overrides it. | PEP 562 lazy `__getattr__` (`nm_home() / "sandbox"` when NM_SANDBOX_ROOT is unset) + update the `LAZY_CONSTANTS` pin + `EXPECTED_PATH` in `tests/test_lazy_constants_guard.py` (guard inventory would move 22 names / 17 modules → 23 / 18). A call-time change would break the exported constant's semantics, so it needs the lazy-constant treatment, not this slice's call-time shape. |
| `tools/captcha.py:531,1168,1310` `_rate_limit_path` / `_audit_path` / `_budget_path` → `NOMORALS_CAPTCHA_DIR` or `~/.config/nomorals/captcha` | **Deliberate XDG config location, not a data-home default.** The three sites share one mechanism (rate-limit / audit / budget state) and only fire when no settings object is present — with settings, the same state already lands under `$NM_HOME/data/captcha/…`. Moving the fallback would relocate config state into the data home. | If the team decides captcha state belongs under the data home, unify the fallback on `nm_path("data", "captcha", …)`; otherwise leave the XDG config dir alone. |
| `tools/models_provision.py:435` `_hf_hub_cache()` → `Path.home() / ".cache" / "huggingface" / "hub"` | **Third-party cache default, not a nomorals-home default.** The Hugging Face hub cache, honouring `HF_HUB_CACHE`/`HF_HOME` first. NM_HOME never owned it. | None — out of the home seam's scope. |
| `tools/models_provision.py:514` | **Detection probe, not a default** (`Path.home().glob(".cache/pywhispercpp/models/*.bin")` — checks whether weights exist). | None. |

### Not defaults — user-supplied paths (expanduser on a parameter)

`expanduser` on a caller-supplied path is not a home fallback; these
are unchanged. Full list: `audio.py:1216,1246`, `browser.py:2012`,
`builders.py:35`, `camwall.py:134`, `captcha.py:1603`,
`code_graph.py:731`, `codews.py:27`, `craftfonts.py:59,201,238,282`,
`craftlauncher.py:258,271`, `deckcraft.py:150,163,246`,
`deliver_report.py:724`, `documents.py:187,192,257`,
`facemcap.py:166`, `figcraft.py:129,185,284`,
`filesystem.py:110,173`, `git.py:50`, `gridcraft.py:169,242`,
`imagedb.py:818`, `import_graph.py:99,271,330`,
`inddutils.py:38,131,132`, `lint.py:71`, `mcp_client.py:1562`,
`media.py:415`, `mocap.py:197`, `pagewise.py:213,261`,
`parsers.py:63`, `photo_editor.py:261,273`,
`proxy_sources.py:687` (`activation_state_for_home(home)` — explicit
home param), `pytest_runner.py:83`, `repo_context.py:245,345`,
`repo_index.py:300,886,929`, `scene_spawn.py:50,53,62`,
`shell.py:320`, `soundcraft.py:125,176,251`,
`studio_extensions.py:114`, `traindata.py:168`,
`vectorcraft.py:136,150,236`, `wordcraft.py:138,207`.
Parameterised, not defaults: `speedtest.py:667,725`
(`run_speed_test(home=None)` — home comes from the caller or the
context settings; no frozen default), `soundcraft.py:134`
(plugin scan under the user's home, not the nomorals home).

### Docstring / comment-only (excluded)

Mentions of `~/.nomorals` / `NM_HOME` in prose, not code paths:
`audio.py:13,1543`, `code_graph.py:196`, `commerce.py:23,50-51,298-299`
(slice-194 fix comments), `deals.py:57-58`,
`price_history.py:82-83` (slice-194 fix comments),
`documents.py:100`, `filesystem.py:167,176`, `imagedb.py:799`,
`mcp_client.py:22`, `mcp_oauth.py:10`, `osint_people.py:332`,
`proxylab.py:1343`, `provisioning_registry.py:52,60,514,524,544`,
`registry.py:2652,3060`, `scriptgen.py:261` (shell snippet),
`ta.py:26,78,87`, `trace_view.py:860`, `traindata.py:137,335`,
`models_provision.py:1760,1923,1956,2268,2391,2411`.

### `health_standalone.py` — nothing to fix

Named in the queue; the file is 59 lines, a thin wrapper delegating
to the health service, with no `NOMORALS_HOME` / `~/.nomorals` /
`Path.home()` / `expanduser` / `NM_HOME` occurrence at all. The
only `path` in the file is a user-supplied media path parameter
(`:54-58`). Census-clean.

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s196/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`); NM_HOME-unset checks `probe_unset_base.txt` /
`probe_unset_after.txt`. Sacrificial `HOME` + isolated `NM_HOME`
throughout; real collaborators (real `Database`, real `ProxyStore`,
real `UnionCatalog` export, fake HTTP client for imagedb).

| Case | before (base) | after |
|---|---|---|
| `devon_os._snapshot_manager()` | home `<sac-HOME>/.nomorals`, db `<sac-HOME>/.nomorals/nomorals.db` — **`NM_HOME` ignored** | home + db under NM_HOME only |
| `filesystem.safe_media_path` (NM_HOME media path) | **REJECTED** (`ValidationError: escapes the workspace`) — NM_HOME media unreachable | OK → the NM_HOME path |
| `filesystem.safe_media_path` (real-home media path) | OK → `<sac-HOME>/.nomorals/data/media/…` | **REJECTED** — the allowlist moved with NM_HOME (the flip, both ways) |
| `imagedb._resolve_image` (URL, no settings) | `img-….bin` under `<sac-HOME>/.nomorals/media/inbound/`, file created | `img-….bin` under NM_HOME `media/inbound/`, file created |
| `native.loader._candidates()` / `_build_out()` | `<sac-HOME>/.nomorals/cache/nmhash.so` | `<NM_HOME>/cache/nmhash.so` (dir created) |
| `proxylab.ProxyLab` (no-settings context) | store dir `<sac-HOME>/.nomorals/proxies` | store dir `<NM_HOME>/proxies` |
| `regex_lab.RegexLabStore()` | `<sac-HOME>/.nomorals/data/regex_sessions.json` | `<NM_HOME>/data/regex_sessions.json` |
| `smarthome._build_integration()` | `smarthome.db` (+`-shm`/`-wal`) under `<sac-HOME>/.nomorals/`, nothing under NM_HOME | `smarthome.db` under NM_HOME only |
| `trace_view.write_trace_page` | `<sac-HOME>/.nomorals/traces/probe-page.html` | `<NM_HOME>/traces/probe-page.html` |
| `union_catalog` export (no path) | `data/union_catalog.jsonl` under `<sac-HOME>/.nomorals/` | `data/union_catalog.jsonl` under NM_HOME only |
| `*_standalone._home_of(None, {})` ×4 | `None` despite NM_HOME set | `<NM_HOME>` (all four) |

NM_HOME-unset tail: the after probe's unset lines are
byte-identical to the base unset lines for every site (the only
diff line is `_candidates()[0]`, the checkout path `base-wt` vs
worktree — not a home resolution). All 14 sites keep the old
`~/.nomorals` default when NM_HOME is unset.

Post-import move: `devon_os`, `native.loader`, and `regex_lab`
pins assert a moved NM_HOME is followed (call-time resolution);
the other sites resolve `nm_home()` on every invocation, the same
guarantee.

## Diagnosis — the seam, and why this shape

- All ten call-time sites are function-body defaults evaluated at
  call time, not module constants: no PEP 562 `__getattr__` was
  needed, and no new lazy constant exists — the fix is `nm_home()`
  / `nm_path(...)` in place of `Path.home()` /
  `os.path.expanduser("~/.nomorals")` / the `"~/.nomorals"` literal
  at each site, with `from ..core.paths import …` at module top.
  The slice-169 guard inventory is therefore unchanged (22 names /
  17 modules) and its 4 tests pass as-is (inside the commerce-after
  run).
- `tools/` (L5) importing `core.paths` (L1) is layer-clean, same
  as slices 194–195; `core.paths` imports only `os`/`pathlib`, so
  no cycle. `tools/native/loader.py` imports it as
  `...core.paths` (three dots — `native` sits one level deeper).
- The standalone quartet is a different mechanism (legacy env
  name, not a frozen literal): the fix adds `NM_HOME` as the
  fallback env source, legacy name still winning — the same
  precedence `health/form.py:980` already uses
  (`NOMORALS_HOME or nm_home()`). No `~/.nomorals` fallback is
  added there, so the "needs a home" raise contract is unchanged.
- The `filesystem.py` allowlist is the one site whose fix changes
  an authorization boundary: with NM_HOME set, media under the
  real `~/.nomorals/data/media/` is no longer allowlisted. That
  is the point of the fix (the allowlist follows the configured
  home), and the pin asserts both directions of the flip.
- The `devon_os` re-pin: `test_layering.py`'s
  `test_tools_devon_os_composition_pin` isolated HOME only, which
  was sufficient while the snapshots leg froze `Path.home()`. The
  leg now follows NM_HOME, so the pin also sets `NM_HOME` to the
  same fresh temp dir (restored in `finally`). Same assertions,
  same strength, comment cites this slice. Without the re-pin the
  9-file isolated run failed `test_16_layering_green` (the
  in-process layering run had already created a `probe` snapshot
  under the shared isolated NM_HOME, so the subprocess run's
  `count == 0` assertion failed); after the re-pin the isolated
  9-file set is green apart from the pre-existing live-archiveorg
  failure.

## What changed

| File | Change |
|---|---|
| `nomorals/tools/devon_os.py` | `_snapshot_manager()` home → `nm_home()`; `from pathlib import Path` removed (now unused — ruff F401). |
| `nomorals/tools/filesystem.py` | `safe_media_path()` allowlist root → `nm_home().resolve()`. |
| `nomorals/tools/imagedb.py` | `_resolve_image()` settings-home fallback → `str(nm_home())`. |
| `nomorals/tools/native/loader.py` | `_candidates()` and `_build_out()` cache → `nm_path("cache")`. |
| `nomorals/tools/proxylab.py` | `ProxyLab.__init__` settings-home fallback → `str(nm_home())` (both branches). |
| `nomorals/tools/regex_lab.py` | `_default_home()` → `nm_home()`. |
| `nomorals/tools/smarthome.py` | `_build_integration()` home → `str(nm_home())`. |
| `nomorals/tools/trace_view.py` | `write_trace_page()` default → `nm_path("traces")`. |
| `nomorals/tools/union_catalog.py` | Export default → `nm_home()`. |
| `nomorals/tools/commitments_standalone.py`, `decisions_standalone.py`, `focus_standalone.py`, `planning_standalone.py` | `_home_of()` env leg → `NOMORALS_HOME or NM_HOME`. |
| `tests/test_tools_home_defaults_slice196.py` | New file: 10 NM_HOME pin tests (one per fixed file; one pin covers the four standalone tools, one shared mechanism). |
| `tests/test_layering.py` | `test_tools_devon_os_composition_pin` also isolates NM_HOME (re-pin, same strength, cites slice 196). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,270 → **53,280** (+10 pin tests), test files 2,556 → **2,557** (+1 new test file), total lines 2,262,343 → **2,262,582**, `nomorals/` lines 1,472,143 → **1,472,151**; total files 5,863 → **5,864**. Date/branch → 2026-12-19 `feat/games-classes-improve-slice196`. |
| `docs/CAPS_SWEEP_SLICE196.md` | This doc. |

No `.py` file was added or removed between regen and commit
(the new test file and the re-pin were in place before regen ran).

### The new tests — fail-on-base verified

All ten new tests were run in a pristine base extraction
(`git archive f4129364`, `~/workspace/cap-sweep-scratch/s196/base-wt`,
only the new test file copied in): they FAIL there
(`newtests_base.txt` — all 10 FAILED) and PASS after the fix
(`newtests_after.txt`, exit 0, 10/10). One pin-test bug was found
and fixed during verification (not a production bug): the first
version of the filesystem pin asserted real-home media was still
allowed with NM_HOME set — the fix correctly rejects it, so the
pin now asserts the rejection (and the reverse under NM_HOME
unset), pinning `ValidationError` specifically.

## Before / after

### Neighbour tests for every touched file (10 files, 3× plain + 1× isolated)

`test_hardware_mesh_standalone.py` (devon_os, native loader),
`test_filesystem_completion.py`, `test_imagedb_godtier.py`,
`test_proxylab.py`, `test_gapfix_regexlab.py`,
`test_gapfix_wemo_c1.py` (smarthome), `test_trace_view.py`,
`test_gapfix_union_catalog.py`,
`test_planning_focus_standalone.py` (standalone quartet),
`test_games_slice5.py` (commitments).

| | before (×3, identical) | after (×3 plain + 1 isolated, identical) |
|---|---|---|
| collected | 332 | **332** |
| passed / failed / skipped | 328 / 4 / 0 | **328 / 4 / 0 — identical failure set** |

The 4 failures are pre-existing at base, same set before and
after (verified by junitxml diff — no before-only or after-only
failures): `test_trace_view` TraceRegistryTests ×3
(`test_trace_list_tool`, `test_trace_show_tool` — actor
`'system' lacks 'db.read'`; `test_trace_replay_tool_no_runner` —
`lacks 'model.call'`: the registry capability gate, same family
as slice-194's `test_tool_tax_and_products`) and
`test_planning_focus_standalone.py::test_commitments_household_honest_when_unmerged`
(the known pre-existing failure). Untouched by this slice.

### Commerce organ tests (13 files + guard)

`test_gapfix_camel.py`, `test_gapfix_music_engine.py`,
`test_commerce_cart_recovery_failures.py`,
`test_commerce_medusa_failures.py`, `test_commerce_pass16.py`,
`test_commerce_standalone.py`, `test_commerce_sweep.py`,
`test_gapfix_commerce.py`, `test_parity17_commerce.py`,
`test_pass91_price_sources_open.py`, `test_six_commerce.py`,
`test_medusa.py`, `test_gapfix_dunning_driver.py`,
plus `tests/test_lazy_constants_guard.py` (4 tests).

| | before | after (plain + isolated) |
|---|---|---|
| collected | 291 | **291** |
| passed / failed / skipped | 276 / 15 / 0 | **276 / 15 / 0 — identical failure set** |

The 15 failures are the slice-194/195 set, unchanged (camel ×3,
music-engine ×7, gapfix_commerce ×1
`test_tool_tax_and_products` — the registry capability gate,
pass91 ×4). Untouched by this slice.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (plain) | after (plain) | after (isolated) |
|---|---|---|---|
| collected | 250 | 250 | 250 |
| passed / failed / skipped | 248 / 1 / 1 | **248 / 1 / 1** | **248 / 1 / 1** |
| failure | `test_8_archiveorg_film_search_live` (live Archive.org search returns no candidates in this cell) | same | same |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same | same |

Two honest notes on this set. (1) The first after-plain attempt
was killed mid-run by a runtime restart at ~28% (no junitxml
written, isolated run never started); retried once per the
slice instructions — the retry completed both runs, and both
attempts are reported here. (2) The first after-isolated run
showed a second failure, `test_16_layering_green` — the devon_os
re-pin was missing at that point (see Diagnosis). After the
re-pin, the isolated run is 248/1/1, identical to before; the
re-pinned `test_layering.py` alone is 35/35 plain
(`layering_after.xml`).

### Slice-169 guard test (inside the commerce-after run)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** |

No guard inventory change was needed: this slice adds no lazy
constant (all fourteen sites are call-time defaults / env reads).

### Ruff on touched files

15 files (13 production + the new pin test file +
`tests/test_layering.py`):

- Before (base blobs via `git show f4129364:` + `--stdin-filename`,
  so the repo config applies; concise format, full output — an
  earlier truncated run undercounted): **32 findings** on the 13
  production files (decisions B904 ×1, filesystem SIM108 ×1,
  imagedb I001 ×2, native loader UP035 ×1, planning B904 ×4,
  proxylab ×23 incl. I001 ×3, UP037 ×7, F822 ×2, E402 ×1, E731 ×1,
  SIM105/108/114/102, UP017 ×2, UP035, UP041 ×2), **3 findings**
  on `test_layering.py` (SIM108 ×2, SIM102 ×1), all pre-existing.
- After: **35 findings total — the same set, same files, lines
  shifted by the edits** (32 on the production files + 3 on
  test_layering.py), **0** on the new pin test file. Two findings
  this slice introduced and fixed before committing: `devon_os.py`
  F401 (`Path` unused after the fix — import removed) and the pin
  file's B017 (blind `pytest.raises(Exception)` — now pins
  `ValidationError` specifically).
- The 35 remaining findings are pre-existing style debt (mostly
  proxylab's UP037/SIM/I001 cluster), untouched by this slice.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,270 → **53,280** (+10 pin tests), test files 2,556 →
**2,557** (+1 new test file), total files 5,863 → **5,864**,
total lines 2,262,343 → **2,262,582** (+239 counted),
`nomorals/` lines 1,472,143 → **1,472,151** (+8 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice196`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,270`, `2,262,343`, `1,472,143`,
`slice195` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s196/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s196/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~243 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 64.1GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–195. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s196/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`<base-wt>` for the base checks) from inside the worktree with a
`nomorals.__file__` guard asserting the worktree copy. No run
resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` were snapshotted before the
work (8,682 files). The plain (non-isolated) pytest runs wrote
three failure-telemetry files into the real home —
`~/.nomorals/failures/agents.partner.json` (runtime_media
`_harvest_play_downloads` StorageErrors, same site as slice 195),
`~/.nomorals/failures/planning.json`
(`graph.sync_from_memory` TypeErrors) and
`~/.nomorals/failures/tools.imagedb.json` (image_exif
FileNotFoundErrors on a `/nonexistent/nope.jpg` fixture).
Per the slice-57 lesson, the three leaked files were moved (not
deleted) to `~/workspace/cap-sweep-scratch/s196/realhome_leaked/`;
`twin.db` verifies `PRAGMA integrity_check: ok` (4 tables).
Final diff vs the before snapshot: identical. Nothing else in the
real home moved.

## Leftovers

- `nomorals/tools/sandbox_code.py:41` — `SANDBOX_ROOT` import-time
  constant (see census): needs the PEP 562 lazy-constant
  treatment + guard inventory update, not this slice's call-time
  shape.
- `nomorals/tools/captcha.py:531,1168,1310` — the XDG config-dir
  trio (see census): deliberate config location; unify under
  `nm_path("data", "captcha", …)` only if the team decides captcha
  state belongs under the data home.
- `nomorals/tools/models_provision.py:435` — HF hub cache
  third-party default; `:514` detection probe. Not nomorals-home
  defaults.
- The old `~/.nomorals/<file>` locations are **not migrated**:
  a bare default now looks under `$NM_HOME/…`; existing files at
  the old location stay readable via an explicit path (same
  treatment as slices 194–195). Note the `filesystem.py`
  allowlist consequence: with NM_HOME set, media under the real
  `~/.nomorals/data/media/` is no longer allowlisted — by design,
  the allowlist follows the configured home.
- Ruff's 35 pre-existing findings on the touched files
  (proxylab ×23, planning B904 ×4, imagedb I001 ×2,
  test_layering SIM ×3, decisions B904 ×1, filesystem SIM108 ×1,
  native loader UP035 ×1) — pre-existing style debt, not this
  slice's home-seam fix.
- The 4 pre-existing neighbour failures, the 15 pre-existing
  commerce failures, and the live-archiveorg 9-file failure —
  all pre-existing at base, unrelated, untouched.
- The slice-161 leftovers in this organ are now all settled, and
  the tools/ census is complete: every genuine home fallback in
  `nomorals/tools/` outside the already-fixed files now honours
  NM_HOME, except the three classified leftovers above
  (sandbox_code constant, captcha XDG trio, HF cache/probe).

## Files changed

- `nomorals/tools/devon_os.py` — snapshot home via `nm_home()`.
- `nomorals/tools/filesystem.py` — media allowlist root via `nm_home()`.
- `nomorals/tools/imagedb.py` — inbound-dir fallback via `nm_home()`.
- `nomorals/tools/native/loader.py` — `.so` cache via `nm_path("cache")`.
- `nomorals/tools/proxylab.py` — proxy-store home fallback via `nm_home()`.
- `nomorals/tools/regex_lab.py` — store default home via `nm_home()`.
- `nomorals/tools/smarthome.py` — smart-home DB home via `nm_home()`.
- `nomorals/tools/trace_view.py` — trace-page dir via `nm_path("traces")`.
- `nomorals/tools/union_catalog.py` — export default via `nm_home()`.
- `nomorals/tools/commitments_standalone.py`,
  `decisions_standalone.py`, `focus_standalone.py`,
  `planning_standalone.py` — `_home_of` also consults `NM_HOME`.
- `tests/test_tools_home_defaults_slice196.py` — new, 10 NM_HOME pin tests.
- `tests/test_layering.py` — devon_os composition pin also isolates NM_HOME.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE196.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s196/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (after probe),
  `probe_unset_base.txt` / `probe_unset_after.txt` (NM_HOME-unset
  tail, byte-identical),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_final.txt` / `realhome_final2.txt`
  (real-home snapshots — see Real-home note),
  `realhome_leaked/` (the three leaked telemetry files, moved not
  deleted), `newtests_base.txt` / `newtests_base.xml` (pin tests
  fail on base, 0/10), `newtests_after.txt` /
  `newtests_after.xml` (pins pass, 10/10),
  `neighbours_before_{1,2,3}.txt/.xml` (332: 328/4/0 ×3),
  `neighbours_after_{1,2,3}.txt/.xml` + `neighbours_after_iso.txt/.xml`
  (332: 328/4/0), `commerce_before.txt/.xml` (291: 276/15/0),
  `commerce_after.txt/.xml` + `commerce_after_iso.txt/.xml`
  (291: 276/15/0), `neighbours9_before.txt/.xml` (250: 248/1/1),
  `neighbours9_after.txt/.xml` (250: 248/1/1 — second attempt
  after a runtime restart killed the first at ~28%),
  `neighbours9_after_iso.txt/.xml` (250: 247/2/1 — before the
  devon_os re-pin) + `neighbours9_after_iso2.txt/.xml` (250:
  248/1/1 — after the re-pin), `layering_after.txt/.xml` (35/35),
  `pins_layering_after.txt/.xml` (45/45),
  `ruff_before.txt` / `ruff_before_findings.txt` /
  `ruff_after.txt` / `ruff_after2.txt` /
  `ruff_after2_findings.txt` (32 base → 32 after on production
  files + 3 pre-existing in test_layering.py + 0 new),
  `stale_after.txt` / `stale_after.xml` (7/7), `regen.txt` (live
  census numbers), `doctor.log` (exit 0, ~243 s, 14 ✓ / 8 ✗),
  `nm_home_doctor/` (fresh doctor home), `iso_home/` +
  `iso_nmhome/` (isolated pytest homes), `fakehome/` + `nmhome/`
  + `fakehome2/` + `probe_run/` + `probe_run2/` (sacrificial
  probe homes), `base-wt/` (pristine-base extraction at `f4129364`
  used for the fail-on-base check and the before probes),
  `tmp/` (pytest TMPDIR).
