# Caps sweep — slice 194: the commerce defaults honour NM_HOME

## What this slice did

Slice 161 fixed the commerce organ's price-history / Medusa / dunning /
standalone defaults and recorded three leftovers in this organ family:
`commerce/store.py:46` `default_commerce_path` (latent `Path.home()`
default, zero no-arg callers), `tools/commerce.py::_recovery()`'s
cart-recovery default, and `tools/price_history.py`'s shopping-DB
default. This slice settles all three. The census also found a fourth
default of the same mechanism in the same three files —
`tools/commerce.py:294`, the `commerce` tool's organ-action home —
and fixed it too. All four now resolve through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_home` /
`nm_path`) at call time. Three new pin tests; no new lazy constant
was needed (every site is a function-body default, already evaluated
at call time), so the slice-169 lazy-constants guard inventory
(22 names / 17 modules) is unchanged and still green. No other organ
was touched.

Worktree `~/workspace/nomorals-2.0-gc-s194`, base `e35d1cd2` (slice
193 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s194/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an isolated
`NM_HOME`; the real `~/.nomorals` and `~/.devon` were snapshotted
before/after every probe and run and are untouched throughout
(`diff realhome_before.txt realhome_final.txt`: identical, 8,682
files).

## Method

1. Read `docs/CAPS_SWEEP_SLICE161.md` and `docs/CAPS_SWEEP_SLICE179.md`
   and followed the home-seam fix shape, then censused the commerce
   organ (`nomorals/commerce/`, `nomorals/tools/commerce.py`,
   `nomorals/tools/price_history.py`) for every import-time default
   path, with callers for each.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp dir
   (so `expanduser("~")` never points at the real home), import the
   modules fresh and drive every default path.
3. Wrote the three pin tests FIRST and proved they FAIL on pristine
   base (`git archive e35d1cd2`, `base-wt/`, only the two new test
   files copied in).
4. Fixed production at the cause, re-ran the probe (before/after),
   the commerce organ tests, the lazy-constants guard, the standard
   9-file neighbour set, ruff, the census regen, and doctor.

## Census — every default in the three files

| Site | Before (base) | Callers | Verdict |
|---|---|---|---|
| `commerce/store.py:46` `default_commerce_path(home=None)` → `Path.home() / "data" / "commerce.json"` | No-arg default ignores `NM_HOME` (`~/data/…`) | **Zero no-arg callers.** Every production caller passes an explicit home: `commands.py:152` (home is a required kwarg; `runtime_memory.py:1243` passes `settings.home_path`, `tools/commerce.py:295` passes the tool home), `dunning.py:125` (`_home(context)`, NM_HOME-derived), `standalone.py:110` (`root`, NM_HOME-derived). All tests pass `tmp_path`. No test calls it with no argument, and no other site in the tree reads `~/data/commerce.json`. | **FROZEN — fixed.** Default is now `nm_home() / "data" / "commerce.json"`. This is a deliberate location move (`~/data/…` → `~/.nomorals/data/…` when NM_HOME is unset) — the module docstring says the store lives under *Devon's home*, and every explicit caller already resolves there. Nothing in-tree depends on the old location. |
| `tools/commerce.py:45-48` `_recovery(db_path="")` → `os.path.expanduser("~/.nomorals/commerce/cart_recovery.db")` | Default ignores `NM_HOME` | 4 no-arg call sites in the same file (`:330` recovery_stats, `:333` recovery_report, `:340` cart_webhook, `:354` run_due_steps); no test callers. | **FROZEN — fixed** (`str(nm_path("commerce", "cart_recovery.db"))`). Unset default byte-identical. |
| `tools/commerce.py:294` `commerce()` organ-action home → `os.path.expanduser("~/.nomorals")` | Same frozen literal, one file up from `_recovery` | The `commerce` tool's products/page/pay/invoice/subscribe/ship/reconcile/ticket/report/tax actions, via `handle_store_commerce(..., home=home)`. | **FROZEN — fixed** (`str(nm_home())`). Fourth default, same file + same mechanism as `_recovery`, so in scope per the slice brief. Unset default byte-identical. |
| `tools/price_history.py:80,102` `_build_engine` / `_build_hunter` → `os.path.expanduser("~/.nomorals")` + `"shopping.db"` when `_lazy_context.db` is None | Default ignores `NM_HOME` | Only via `_get_engine` / `_get_hunter` (tool fetch path). | **FROZEN — fixed** (`str(nm_home())`, both sites). Unset default byte-identical. |
| `commerce/commands.py:200` `_cart` | Takes the passed `home` | Parameterised, not a violation — unchanged. |
| `commerce/standalone.py:143` | `root / "commerce" / "cart_recovery.db"`, root from `_home` (slice-161 `nm_home()`) | Parameterised — unchanged. |
| `commerce/price_history.py:1353` `_db_path_for(home)` | Takes a home param; the no-home path is the slice-161 lazy store default | Clean — unchanged. |
| `commerce/dunning.py:75` `_home` | Slice-161 fallback via `nm_home()` | Clean — unchanged. |
| `tools/deals.py:59,89` | Same `~/.nomorals/shopping.db` shape as site 3 | **Leftover** — outside the three files in scope; same fix shape applies there. |

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s194/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`); NM_HOME-unset check `probe_unset.txt`.
Sacrificial `HOME` + isolated `NM_HOME` throughout.

| Case | before (base) | after |
|---|---|---|
| `default_commerce_path()` | `<sac-HOME>/data/commerce.json` — **`NM_HOME` ignored** | `<NM_HOME>/data/commerce.json` = `nm_home() / "data" / "commerce.json"` |
| `_recovery().db_path` | `<sac-HOME>/.nomorals/commerce/cart_recovery.db`; DB created there, nothing under NM_HOME | `<NM_HOME>/commerce/cart_recovery.db`; DB created there, nothing under `<sac-HOME>/.nomorals/` |
| `commerce` tool `products add` (fake registry — see note) | Not reached: `registry.call` refuses with `actor 'system' lacks 'network'` (the same gate behind pre-existing `test_tool_tax_and_products`, see below) | `ok True, "product added: Probe yam"`; `data/commerce.json` under NM_HOME only, nothing under `<sac-HOME>/.nomorals/` or `<sac-HOME>/data/` |
| `_build_engine()` | ok; `shopping.db` (+`-shm`/`-wal`) under `<sac-HOME>/.nomorals/`, nothing under NM_HOME | ok; `shopping.db` under NM_HOME only |
| `_build_hunter()` | `RuntimeError` (credential vault locked — pre-existing, unrelated); `shopping.db` already created under `<sac-HOME>/.nomorals/` before the vault open | Same `RuntimeError`; `shopping.db` now under NM_HOME only (same two lines as `_build_engine`, proven by the pin test with the vault mocked) |
| Post-import move (`NM_HOME` A → B after import) | `default_commerce_path()` stays `<sac-HOME>/data/commerce.json` — **frozen, ignores NM_HOME entirely** | Follows to `<B>/data/commerce.json`; `_recovery()` likewise follows to `<B>/commerce/cart_recovery.db` |

### NM_HOME unset (default must not move, except site 1's deliberate move)

`probe_unset.txt`: `_recovery()` → `<fakehome>/.nomorals/commerce/cart_recovery.db`,
commerce-tool `products add` → `<fakehome>/.nomorals/data/commerce.json`,
`_build_engine()` → `<fakehome>/.nomorals/shopping.db` — all
byte-identical to the old defaults. `default_commerce_path()` →
`<fakehome>/.nomorals/data/commerce.json` — the intended move from
`~/data/commerce.json` (see census: no caller depends on the old
location).

### Registry capability-gate note (probe case 3, and a pre-existing failure)

Driving the `commerce` tool through the real `ToolRegistry.call`
returns `Err(policy.denied: actor 'system' lacks 'network')` in this
cell — the gate fires before the closure (and its home resolution)
ever runs. The after-probe and the pin test therefore drive the
registered `commerce` function through a bare fake registry
(`register` + a `register(name)` decorator that captures the
function), which reaches the home resolution directly. The same
gate is the cause of the pre-existing `test_tool_tax_and_products`
failure: at base it fails with `assert False` on exactly that
`Err(policy.denied … lacks 'network')` outcome
(`commerce_before.txt:311-330`). The gate is out of this slice's
scope; the failure is identical before and after, and the slice's
line-294 change cannot affect it (the closure never runs under the
gate).

## Diagnosis — the seam, and why this shape

- All four sites are function-body defaults evaluated at call time,
  not module constants: no PEP 562 `__getattr__` was needed, and no
  new lazy constant exists — the fix is `nm_home()` / `nm_path(...)`
  in place of `Path.home()` / `os.path.expanduser("~/.nomorals")`
  at each site. The slice-169 guard inventory is therefore
  unchanged (22 names / 17 modules) and its 4 tests pass as-is.
- The seam is `nomorals/core/paths.py`: `nm_home()` reads `NM_HOME`
  at call time (default `~/.nomorals`), `nm_path(*parts)` joins
  under it. `tools/` (L5) importing `core.paths` (L1) is
  layer-clean, same as `commerce/` in slice 161; `core/paths.py`
  imports only `os`/`pathlib`, so no cycle.
- Site 1 is the only site whose unset default moves, and the move is
  the point: the store's own docstring lays it out as
  `<home>/data/commerce.json` "pointed at Devon's home", and every
  explicit caller already lands under `~/.nomorals/data/` when
  `NM_HOME` is unset. The census proves no caller depends on the
  old `~/data/` location, so the move breaks nothing in-tree.
  Existing `~/data/commerce.json` files are **not** migrated: a bare
  default no longer looks there, but the file stays readable via an
  explicit path — same treatment as slice 179's `.devon` group-trips
  data.

## What changed

| File | Change |
|---|---|
| `nomorals/commerce/store.py` | `default_commerce_path` no-arg fallback `Path.home()` → `nm_home()`; `from ..core.paths import nm_home` added; docstring records the slice-194 move and why it is safe. (+6 / −2 lines) |
| `nomorals/tools/commerce.py` | `_recovery()` default → `str(nm_path("commerce", "cart_recovery.db"))`; `commerce()` organ-action home `os.path.expanduser("~/.nomorals")` → `str(nm_home())`; `from ..core.paths import nm_home, nm_path` added at top. |
| `nomorals/tools/price_history.py` | `_build_engine` and `_build_hunter` home fallback → `str(nm_home())` (both sites); `from ..core.paths import nm_home` added at top. |
| `tests/test_gapfix_commerce.py` | New `test_default_commerce_path_honours_nm_home` (NM_HOME set after import → `<NM_HOME>/data/commerce.json`; explicit home wins; post-import move followed; unset → `<fakehome>/.nomorals/data/commerce.json`) and `test_tools_commerce_defaults_honour_nm_home` (`_recovery()` path + file under NM_HOME, explicit `db_path` wins, commerce-tool `products add` via a fake registry writes under NM_HOME, unset fallback under `~/.nomorals`). |
| `tests/test_gapfix_camel.py` | New `test_tools_price_history_shopping_db_honours_nm_home` (mocked `Database`/`BrowserSession`/`make_naija_shopping`/`open_vault`/`AccountManager`/`NaijaDealHunter`; `_build_engine` and `_build_hunter` both pass `<NM_HOME>/shopping.db`; unset → `<fakehome>/.nomorals/shopping.db`). `from unittest import mock` added at module level. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,266 → **53,269** (+3 pin tests), total lines 2,262,195 → **2,262,305**, `nomorals/` lines 1,472,134 → **1,472,142**; files unchanged (2,556 test files, 5,863 files, 3,280 `nomorals/` files). Date/branch → 2026-12-19 `feat/games-classes-improve-slice194`. |
| `docs/CAPS_SWEEP_SLICE194.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

All three new tests were run in a pristine base extraction
(`git archive e35d1cd2`, `~/workspace/cap-sweep-scratch/s194/base-wt`,
only the two new test files copied in): they FAIL there
(`newtests_base.txt` — all three FAILED) and PASS after the fix
(`newtests_after.txt`, exit 0).

## Before / after

### Commerce organ tests (13 files + guard)

`test_gapfix_camel.py`, `test_gapfix_music_engine.py`,
`test_commerce_cart_recovery_failures.py`,
`test_commerce_medusa_failures.py`, `test_commerce_pass16.py`,
`test_commerce_standalone.py`, `test_commerce_sweep.py`,
`test_gapfix_commerce.py`, `test_parity17_commerce.py`,
`test_pass91_price_sources_open.py`, `test_six_commerce.py`,
`test_medusa.py`, `test_gapfix_dunning_driver.py`,
plus `tests/test_lazy_constants_guard.py` (4 tests).

| | before | after |
|---|---|---|
| collected | 283 | **290** (+3 pin tests + 4 guard tests) |
| passed / failed / skipped | 268 / 15 / 0 | **275 / 15 / 0 — identical failure set** |

The 15 failures are pre-existing at base, same set before and
after (verified by junitxml diff — no before-only or after-only
failures): `test_gapfix_camel` ×3 (`test_chart_deterministic`,
`test_chart_true_start_date_not_watch_date` — chart rung is `pil`,
not `matplotlib`, in this cell; `test_ensure_job_idempotent` —
fake-scheduler state), `test_gapfix_music_engine` ×7 (chart fonts /
music card ×4 / shared progress sink ×2), `test_gapfix_commerce`
×1 (`test_tool_tax_and_products` — the registry capability gate,
see the probe note above), `test_pass91_price_sources_open` ×4
(OHLCV / health-loop live-fetch). Untouched by this slice.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | 249 / 0 / 1 | **249 / 0 / 1 — identical** |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same |

### Slice-169 guard test (inside the commerce-after run)

| | before | after |
|---|---|---|
| collected | 4 | 4 |
| passed / failed | **4 / 0** | **4 / 0** |

No guard inventory change was needed: this slice adds no lazy
constant (all four sites are call-time function defaults).

### Ruff on touched files

5 files (`nomorals/commerce/store.py`,
`nomorals/tools/commerce.py`, `nomorals/tools/price_history.py`,
`tests/test_gapfix_commerce.py`, `tests/test_gapfix_camel.py`):

- Before (base blobs via `git show e35d1cd2:` + `--stdin-filename`,
  so the repo config applies): **0 findings** on all 5 files.
- After: **0 findings** on all 5 files — "All checks passed!" on
  every file.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,266 → **53,269** (+3 pin tests), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,262,195 → **2,262,305** (+110 counted),
`nomorals/` lines 1,472,134 → **1,472,142** (+8 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice194`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,266`, `2,262,195`, `1,472,134`,
`slice193` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s194/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s194/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~235 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 64.8GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–193. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s194/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout. (The first
`python` invocation failed outright — no `python` on PATH in this
cell; the venv `~/.venv-s10/bin/python` was used throughout after
that.)

## Leftovers

- `nomorals/tools/deals.py:59,89` — the same `~/.nomorals/shopping.db`
  default shape as `tools/price_history.py`, outside this slice's
  three files. Same fix shape applies there; its own slice.
- The old `~/data/commerce.json` location is **not migrated**:
  existing files there stay readable via an explicit path, but a
  bare `default_commerce_path()` no longer looks there (see
  Diagnosis).
- `test_tool_tax_and_products` still fails at base in this cell —
  the registry capability gate (`actor 'system' lacks 'network'`)
  fires before the `commerce` tool closure runs. That gate, and
  whether the tool test should run with a capability-granting
  actor, is a separate question, not this slice's home-seam fix.
- The other 14 pre-existing commerce failures (camel chart ×2 +
  job ×1, music-engine ×7, pass91 ×4) — all pre-existing at base,
  unrelated, untouched.
- `_build_hunter()` still raises `RuntimeError` (credential vault
  locked) on a fresh home with no owner credential — pre-existing,
  unrelated to the home resolution; the shopping-DB path it
  computes is now correct, proven by the pin test with the vault
  mocked.
- Ruff on the touched files is clean (0 findings before and after)
  — nothing to carry.
- The slice-161 leftovers in this organ are now all settled:
  `store.py:46`, `tools/commerce.py::_recovery()`,
  `tools/price_history.py` shopping DB — done in this slice.

## Files changed

- `nomorals/commerce/store.py` — no-arg default via `nm_home()`.
- `nomorals/tools/commerce.py` — `_recovery()` default via
  `nm_path`; organ-action home via `nm_home()`.
- `nomorals/tools/price_history.py` — `_build_engine` /
  `_build_hunter` shopping-DB home via `nm_home()`.
- `tests/test_gapfix_commerce.py`, `tests/test_gapfix_camel.py` —
  3 new NM_HOME pinning tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE194.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s194/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (after probe, incl. the
  fake-registry site-4 drive), `probe_unset.txt` (NM_HOME-unset
  default), `realhome_before.txt` /
  `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` / `realhome_final.txt`
  (real-home snapshots — untouched),
  `commerce_before.txt` / `commerce_before.xml` (283: 268/15/0),
  `commerce_after.txt` / `commerce_after.xml` (290: 275/15/0,
  incl. the 4 guard tests),
  `neighbours_before.txt` / `neighbours_before.xml` (250: 249/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (250: 249/0/1),
  `newtests_base.txt` / `newtests_base.xml` (3 new tests fail on
  base), `newtests_after.txt` / `newtests_after.xml` (3 new tests
  pass), `ruff_before.txt` / `ruff_after.txt` (0 findings both
  sides, 5 files each), `stale_after.txt` / `stale_after.xml`
  (7/7), `regen.txt` (live census numbers),
  `doctor.log` (exit 0, ~235 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome/` + `fakehome2/` + `nmhome/` + `nmhome_moved/`
  (sacrificial pytest/probe homes), `base-wt/` (pristine-base
  extraction at `e35d1cd2` used for the fail-on-base check of the
  new tests), `tmp/` (pytest TMPDIR).
