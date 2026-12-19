# Caps sweep — slice 161: commerce price-history default DB honours NM_HOME

## What this slice did

Slice 160 left a pre-existing behaviour note for the next organ:
`commerce/price_history.py:_DEFAULT_DB` was
`~/.nomorals/commerce/price_history.db` regardless of `NM_HOME`, so a
default `PriceHistoryStore()` — and the no-context price-history tick —
read/wrote the REAL home even in an isolated-home drive. This slice
fixes the defect at its cause, in the exact slice-160 shape: the
default DB path now resolves lazily through the repo's existing
home-resolution seam (`nomorals/core/paths.py`, `nm_path`), at
construction time instead of import time. The same-shape violations
in the same organ family (`commerce/medusa.py` inline default,
`commerce/dunning.py` and `commerce/standalone.py` `~/.nomorals`
fallbacks, and the tick's own `_resolve_home` fallback) are fixed in
the same slice; two new tests pin the behaviour. No other organ was
touched.

Worktree `~/workspace/nomorals-2.0-gc-s161`, base `be6ba69d` (slice 160
head), venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe and pytest run — see the editable-install trap
below). `TMPDIR=~/workspace/cap-sweep-scratch/s161/tmp`. All probes
and pytest runs used a sacrificial `HOME` plus an isolated `NM_HOME`
so no run touches the real home (the real `~/.nomorals/commerce/`
was snapshotted before/after every probe and run: untouched
throughout — `price_history.db` still 2026-12-10 14:26,
`stores.db` still 2026-12-12 06:45).

## Method

1. Read `docs/CAPS_SWEEP_SLICE160.md` and followed its fix shape
   exactly, then mapped `nomorals/commerce/price_history.py` in full:
   every DB-path touchpoint, every constructor/entry point that opens
   the DB, and every reference to `_DEFAULT_DB`, `_db_path_for`,
   `_resolve_home`, `expanduser`, `Path.home`, `~/.nomorals`.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp dir
   (so `expanduser("~")` never points at the real home), import the
   module fresh and drive every default path.
3. Diagnosed the seam: `nomorals/core/paths.py` (`nm_home()` /
   `nm_path(*parts)`) is the canonical home-resolution seam —
   `NM_HOME` wins, default `~/.nomorals` — and it already expresses
   the commerce sub-path (`nm_path("commerce", "price_history.db")`),
   so it needed no extension, and no second home-resolution helper
   was invented.
4. Fixed production at the cause, added two pinning tests, re-ran the
   probe (before/after), the commerce organ tests, the standard
   9-file neighbour set, `test_mongo_p5.py`, the touched test files,
   ruff, the census regen, and doctor.

## Per-path map — which paths were frozen, which already correct

| Path | Before (base) | Verdict |
|---|---|---|
| `PriceHistoryStore.__init__` (`:792`, `path = db_path or os.path.expanduser(_DEFAULT_DB)`) | Default construction created the DB under `~/.nomorals/commerce/` | **FROZEN — fixed** (lazy `_default_db_path()` via `nm_path`) |
| `check_all(store=None)` (`:1278`) | Constructs `PriceHistoryStore()` → frozen default | **FROZEN — fixed** by the store change (no code of its own) |
| `run_price_history_tick_once()` with no `home`/`context` (`_resolve_home` fallback `"~/.nomorals"`, `:1327`) | Tick wrote under `~` | **FROZEN fallback — fixed** (fallback now `str(nm_home())`) |
| `run_price_history_tick_once(home=…)` | Wrote under the passed home | Already correct — unchanged |
| `run_price_history_tick_once(context=…)` (production path: autonomy tool passes `context=_context`, `settings.home` is NM_HOME-derived) | Wrote under the context home | Already correct — unchanged |
| `tools/price_history.py::_store_of` no-home branch | Falls through to `PriceHistoryStore()` → frozen default | Fixed by the store change; `tools/` itself untouched |
| `ensure_price_history_job` | Registers the job only; no DB path | Clean |
| `medusa.py:278` `StoreManager.__init__` inline `os.path.expanduser("~/.nomorals/commerce/stores.db")` | Default construction created `stores.db` under `~`; live callers `tools/commerce.py::_store_manager()` and `agents/partner/runtime_memory.py:1183` both call `StoreManager()` with no path | **FROZEN — fixed** (lazy `nm_path("commerce", "stores.db")`) |
| `dunning.py:73-74` `_home(context)` fallback `"~/.nomorals"` | No-settings context resolved to `~` | **FROZEN fallback — fixed** (`str(nm_home())`) |
| `standalone.py:49` `_home(home)` fallback `Path("~/.nomorals")` | No-home `status()`/CLI resolved to `~` | **FROZEN fallback — fixed** (`nm_home()`) |
| `commands.py:200` cart-recovery DB | Takes the passed `home` (from `standalone._home`) | Parameterised, not a violation — unchanged |
| `store.py:46` `default_commerce_path(home=None)` → `Path.home() / "data" / "commerce.json"` | No no-arg caller anywhere in the repo (grep: zero); changing it would MOVE the default location (`~/data/…` → `~/.nomorals/data/…`), a different defect | Left as-is — leftover |
| `cart_recovery.py` | `db_path` is a required positional; no default | Clean |

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s161/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`, base cases re-run in `probe_after_base.txt`);
NM_HOME-unset check `probe_unset.txt`.

### Case 1 — isolated NM_HOME, sacrificial HOME (the defect)

| | before (base) | after |
|---|---|---|
| `price_history._DEFAULT_DB` | `~/.nomorals/commerce/price_history.db` (literal, unexpanded) | `<NM_HOME>/commerce/price_history.db` (= `nm_path("commerce", "price_history.db")`) |
| under NM_HOME? | **False** | **True** |
| `PriceHistoryStore()` | DB created under `~/.nomorals/commerce/` (`.db` + `-shm` + `-wal`), nothing under NM_HOME | DB created under NM_HOME only; files under HOME: `[]` |
| `tick()` no-args | `ok True, checked 0, alerts 0` — DB under `~` | `ok True, checked 0, alerts 0` — same shape, DB under NM_HOME only |
| `tick(home=NM_HOME)` | `ok True` — DB under NM_HOME | `ok True` — identical |
| `tick(context settings.home=NM_HOME)` | `ok True` — DB under NM_HOME | `ok True` — identical |
| `check_all()` default | `[]` — via the frozen store default | `[]` — via the lazy default, under NM_HOME only |
| `StoreManager()` (medusa) | `stores.db` created under `~`, nothing under NM_HOME | `stores.db` created under NM_HOME only |
| `dunning._home(None)` | `<sac-HOME>/.nomorals` | `<NM_HOME>` |
| `standalone._home(None)` | `<sac-HOME>/.nomorals` | `<NM_HOME>` |

The base run proves the defect end to end: with `NM_HOME` isolated,
the default store, the no-context tick, and the default Medusa
registry all still wrote to `~` (in the real world, the real home —
here the sacrificial stand-in, so the real home was never touched).

### Case 2 — NM_HOME unset (default must not move)

Before and after, identical:
`price_history._DEFAULT_DB` =
`<HOME>/.nomorals/commerce/price_history.db` =
`nm_path("commerce", "price_history.db")`; default store construction
creates the DB there; `dunning._home(None)` and
`standalone._home(None)` both return `<HOME>/.nomorals`. The default
location is unchanged when `NM_HOME` is unset.

### Case 3 — laziness (after only): NM_HOME moved AFTER import

Imported with `NM_HOME=A`, then set `NM_HOME=B` post-import:

- `price_history._DEFAULT_DB` at import: `<A>/commerce/price_history.db`;
  after the move: `<B>/commerce/price_history.db` — follows B, not A
  (the base probe proves the old constant did not move:
  `_DEFAULT_DB` stayed `~/.nomorals/commerce/price_history.db`
  while `nm_path` followed the moved home).
- A fresh `PriceHistoryStore()` construction after restoring `NM_HOME`
  wrote only under the restored home; files under the moved home and
  under HOME: `[]`.

The old constant was evaluated at import time (frozen); the fix
resolves at construction/call time, so a test that sets `NM_HOME`
after import still gets the isolated path.

### Case 4 — override hook still works (after only)

`mock.patch("nomorals.commerce.price_history._DEFAULT_DB", <tmp>)`
still wins (patched read returns the tmp path, construction creates
the patched file, patch exit restores the lazy default); a plain
`setattr` likewise; `del` restores the lazy default. No test patch
site for this module exists in the tree (grep: none), but the hook
keeps the slice-160 shape so any future patch site keeps working.

### Case 5 — explicit db_path wins (after only)

`PriceHistoryStore(db_path=<explicit>)` creates the explicit file;
it is not the default. Unchanged behaviour, proven, not assumed.

## Diagnosis — the seam, and why this shape

- `_DEFAULT_DB` was a module-level constant evaluated at import time
  (`"~/.nomorals/commerce/price_history.db"`, `price_history.py:91`),
  consumed as the fallback at `:792`
  (`path = db_path or os.path.expanduser(_DEFAULT_DB)`). Import-time
  evaluation is the cause: no later `NM_HOME` change can move it.
  The fix therefore had to be "resolve lazily via the seam", not
  "recompute at import".
- `_resolve_home`'s fallback (`str(h or "~/.nomorals")`, `:1327`)
  is the same defect on the tick drive path: with no home and no
  context it ignores `NM_HOME` even though the seam exists. Its
  fallback is now `str(nm_home())` — explicit home and
  `context.settings.home` still win first, and the default when
  `NM_HOME` is unset is byte-identical.
- The seam is `nomorals/core/paths.py`: `nm_home()` reads `NM_HOME`
  at call time (default `~/.nomorals`), `nm_path(*parts)` joins
  under it. Commerce (L4) importing `core.paths` (L1) is
  layer-clean, and `core/paths.py` imports only `os`/`pathlib`, so
  no cycle. The seam already expresses both commerce sub-paths
  (`nm_path("commerce", "price_history.db")`,
  `nm_path("commerce", "stores.db")`), so it needed no extension —
  and no second home-resolution helper was invented in the commerce
  package.
- Consumers of `_DEFAULT_DB` (tree-wide grep): only
  `price_history.py` itself. No test patch site exists.
- Seeded-sample behaviour is preserved by construction: the tick
  under an isolated home reads the DB it just wrote there (the
  after-probe tick returns the same `ok/checked/alerts` shape).

### Editable-install trap (caught live)

The first base-probe run resolved `nomorals` to the editable-install
checkout (`~/workspace/nomorals-2.0/nomorals/__init__.py`) instead of
the worktree: running a script file puts the script's directory first
on `sys.path`, and the editable finder then shadows `PYTHONPATH`.
That run's output was discarded. All probes and pytest runs after
that were run from inside the worktree — `python -c` with
`sys.path.insert(0, <worktree>)` for probes, `python -m pytest` for
tests (whose `sys.path[0]` is the cwd) — and a guard test asserted
`nomorals.__file__` starts with the worktree path before any result
was trusted.

## What changed

| File | Change |
|---|---|
| `nomorals/commerce/price_history.py` | Import-time `_DEFAULT_DB` constant replaced by `_default_db_path()` (lazy, via `nm_path("commerce", "price_history.db")`, honouring a reassigned `_DEFAULT_DB` first) + PEP 562 module `__getattr__` for `_DEFAULT_DB` (precedent: `nomorals/books/outline.py:34`, as used in slice 160); `__init__` uses `db_path or _default_db_path()`; `_resolve_home` fallback `"~/.nomorals"` → `str(nm_home())`; `from ..core.paths import nm_home, nm_path` added. Default when `NM_HOME` is unset is byte-identical to before. |
| `nomorals/commerce/medusa.py` | Same shape for the registry DB: `__init__` uses `db_path or str(nm_path("commerce", "stores.db"))`; `from ..core.paths import nm_path` added. (No module constant existed, so no `__getattr__` was needed.) |
| `nomorals/commerce/dunning.py` | `_home` fallback `"~/.nomorals"` → `str(nm_home())`; `from ..core.paths import nm_home` added. |
| `nomorals/commerce/standalone.py` | `_home` fallback `Path("~/.nomorals").expanduser()` → `nm_home()`; `from ..core.paths import nm_home` added. |
| `tests/test_gapfix_camel.py` | New `test_default_db_honours_nm_home`: NM_HOME set after import → default resolves under it; construction writes only there; explicit `db_path` wins; default unchanged when `NM_HOME` is unset. |
| `tests/test_medusa.py` | New `test_default_db_honours_nm_home`: same pin for the Medusa registry default. |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,224 → **53,226** (+2 new tests), total lines 2,259,418 → **2,259,480**, `nomorals/` lines 1,471,499 → **1,471,520**; files unchanged (2,555 test files, 5,862 files, 3,280 `nomorals/` files). Date/branch → 2026-12-18 `feat/games-classes-improve-slice161`. |
| `docs/CAPS_SWEEP_SLICE161.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new tests — fail-on-base verified

Both new tests were run in a pristine base extraction
(`git archive be6ba69d`, `~/workspace/cap-sweep-scratch/s161/base-wt`,
only the two new test files copied in): they FAIL there
(`test_default_db_honours_nm_home` at `test_gapfix_camel.py` and at
`test_medusa.py:387` — the default resolves under `~`, not the tmp
`NM_HOME`) and PASS after the fix
(`newtests_base.txt` / `newtests_after.txt`).

## Before / after

### Commerce organ tests (13 files)

`test_gapfix_camel.py`, `test_gapfix_music_engine.py`,
`test_commerce_cart_recovery_failures.py`,
`test_commerce_medusa_failures.py`, `test_commerce_pass16.py`,
`test_commerce_standalone.py`, `test_commerce_sweep.py`,
`test_gapfix_commerce.py`, `test_parity17_commerce.py`,
`test_pass91_price_sources_open.py`, `test_six_commerce.py`,
`test_medusa.py`, `test_gapfix_dunning_driver.py`.

| | before | after |
|---|---|---|
| collected | 281 | **283** (+2 new tests) |
| passed / failed / skipped | 266 / 15 / 0 | **268 / 15 / 0 — identical failure set** |

The 15 failures are pre-existing at base, same set before and
after (verified by junitxml diff — no before-only or after-only
failures): `test_gapfix_camel` ×3 (`test_chart_deterministic`,
`test_chart_true_start_date_not_watch_date` — chart rung is `pil`,
not `matplotlib`, in this cell; `test_ensure_job_idempotent` —
fake-scheduler state), `test_gapfix_music_engine` ×6 (chart fonts /
music card / shared progress sink), `test_gapfix_commerce` ×1
(`test_tool_tax_and_products`), `test_pass91_price_sources_open`
×4 (OHLCV / health-loop live-fetch). The 3 camel failures
reproduce alone at base, so they are not a combined-run flake.
Untouched by this slice.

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

### Price-history organ — `test_mongo_p5.py`

| | before | after |
|---|---|---|
| collected | 478 | 478 |
| passed / failed / skipped | 10 / 0 / 468 | **10 / 0 / 468 — identical** |

### Own / touched test files

| file | before | after |
|---|---|---|
| `tests/test_gapfix_camel.py` + `tests/test_medusa.py` (full files) | — | **58 tests, 55 passed / 3 failed** (the 3 pre-existing camel failures above) |
| `tests/test_stale_numbers.py` (7 tests, full file, after census regen) | — | **7/7 pass** |

### Ruff on touched files

6 files (`nomorals/commerce/price_history.py`,
`nomorals/commerce/medusa.py`, `nomorals/commerce/dunning.py`,
`nomorals/commerce/standalone.py`, `tests/test_gapfix_camel.py`,
`tests/test_medusa.py`):

- Before (5 files; `test_medusa.py` was not in the before set):
  **7 errors**, all pre-existing (UP035 ×1, SIM105 ×1, SIM118 ×1,
  UP012 ×1, I001 ×2, SIM401 ×1).
- After: **10 errors** — the 7 above plus 3 more in
  `test_medusa.py` (I001, F401 `PROVISIONING` unused, F841 `mgr2`
  unused), all three proven pre-existing by running ruff on the
  base blob of `test_medusa.py` (`test_medusa_base.py` in scratch).
  Nothing new on any changed line; no finding touches the new
  tests' lines.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s161/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s161/tmp`.

- Attempt 1 was killed by a runtime restart mid-run (log ends
  21:44, `interrupted`); per the slice rules it was discarded and
  the whole verification re-run from scratch — it is not reported
  as a result.
- Attempt 2 (from scratch): exit code **0**, ~243 s (~4.1 min,
  21:44:20 → 21:48:23 UTC), captured directly from the foreground
  run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 75.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slice 160. The 8 ✗ are all "not provisioned/installed on this
  machine yet — provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s161/doctor.log`.

## Leftovers

- Same `_DEFAULT_DB` import-time-freeze shape in other organs (slice
  160's list, minus commerce now done: `health/challenges.py`,
  `marketing/competitor.py`, `marketing/guardrails.py`,
  `matching/batches.py`, `matching/questionnaire.py`,
  `social/profiles.py`, `social/voice_notes.py`,
  `travel/watchers.py`, `travel/whitelabel.py`,
  `triggers/saved_search.py`). Same fix shape applies per organ
  (lazy `_default_db_path()` via `nm_path` + PEP 562 `__getattr__`
  so existing patch sites keep working); each organ is its own
  slice — not sprawled into here.
- `nomorals/commerce/store.py:46` `default_commerce_path(home=None)`
  → `Path.home() / "data" / "commerce.json"`: latent same-shape
  default with zero no-arg callers in the repo. Changing it would
  move the default location (`~/data/…` → `~/.nomorals/data/…`),
  so it needs a deliberate call on the intended location, not a
  mechanical seam swap — left for a follow-up.
- `tools/commerce.py:45-48` `_recovery()` still defaults the
  cart-recovery DB to
  `os.path.expanduser("~/.nomorals/commerce/cart_recovery.db")`,
  and `tools/price_history.py` `_build_engine`/`_build_hunter`
  still default the shopping DB to `~/.nomorals/shopping.db` —
  both are in `nomorals/tools/`, outside this slice's
  `nomorals/commerce/` scope; same fix shape applies there.
- `tests/test_gapfix_camel.py` 3 failures, `test_gapfix_music_engine`
  6 failures, `test_gapfix_commerce` 1 failure,
  `test_pass91_price_sources_open` 4 failures — all pre-existing at
  base, unrelated to this slice, untouched.
- `test_stale_numbers.py` was failing at base (stale census) and is
  green after this slice's regen; the next slice that moves a census
  number must regen again with the same one-step command.

## Files changed

- `nomorals/commerce/price_history.py` — lazy default DB via
  `nm_path` + PEP 562 `__getattr__` for `_DEFAULT_DB`; `_resolve_home`
  fallback via `nm_home()`.
- `nomorals/commerce/medusa.py` — lazy default registry DB via
  `nm_path`.
- `nomorals/commerce/dunning.py`, `nomorals/commerce/standalone.py`
  — `_home` fallbacks via `nm_home()`.
- `tests/test_gapfix_camel.py`, `tests/test_medusa.py` — 2 new
  NM_HOME pinning tests.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE161.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s161/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after_base.txt` (base cases re-run after the fix),
  `probe_after.py` / `probe_after.txt` (laziness + hook + explicit),
  `probe_unset.txt` (NM_HOME-unset default),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_before_after.txt` / `realhome_after_probe_after.txt` /
  `realhome_final.txt` (real-home snapshots — untouched),
  `commerce_before.txt` / `commerce_before.xml` (281: 266/15/0),
  `commerce_after.txt` / `commerce_after.xml` (283: 268/15/0),
  `camel_before.txt` / `camel_before.xml` (3 pre-existing failures,
  alone at base),
  `neighbours_before.txt` / `neighbours_before.xml` (249: 248/0/1),
  `neighbours_after.txt` / `neighbours_after.xml` (249: 248/0/1),
  `mongo_before.xml` / `mongo_after.xml` (478: 10/0/468, identical),
  `touched_after.txt` / `touched_after.xml` (58: 55/3),
  `newtests_after.txt` / `newtests_after.xml` (2 new tests pass),
  `newtests_base.txt` / `newtests_base.xml` (2 new tests fail on base),
  `ruff_before.txt` (5 files: 7 errors),
  `ruff_after.txt` (6 files: 10 errors, 3 proven pre-existing in
  base `test_medusa.py`), `test_medusa_base.py` /
  `test_gapfix_camel_base.py` (base blobs for the ruff check),
  `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers),
  `doctor.log` (attempt 2: exit 0, ~243 s),
  `nm_home_doctor/` (fresh doctor home),
  `fakehome/` + `fakehome2/` + `fakehome3/` + `nmhome/` + `nmhome2/`
  (sacrificial pytest/probe homes), `base-wt/` (pristine-base
  extraction at `be6ba69d` used for the fail-on-base check of the
  new tests), `tmp/` (pytest TMPDIR).
