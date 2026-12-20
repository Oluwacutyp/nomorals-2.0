# Caps sweep — slice 195: the deals defaults honour NM_HOME

## What this slice did

Slice 194 fixed the commerce organ's shopping-DB default in
`tools/price_history.py` and recorded one leftover in the same
organ family: `tools/deals.py:59,89` — the same
`~/.nomorals/shopping.db` shape, outside that slice's three
files. This slice settles it. Both sites now resolve through the
repo's existing home-resolution seam (`nomorals/core/paths.py`,
`nm_home`) at call time. One new pin test; no new lazy constant
was needed (both sites are function-body defaults, already
evaluated at call time), so the slice-169 lazy-constants guard
inventory (22 names / 17 modules) is unchanged and still green.
No other file was touched.

Worktree `~/workspace/nomorals-2.0-gc-s195`, base `db2e0694` (slice
194 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe and pytest run). `TMPDIR=~/workspace/cap-sweep-scratch/s195/tmp`.
All probes and pytest runs used a sacrificial `HOME` plus an
isolated `NM_HOME` where noted; the real `~/.nomorals` and
`~/.devon` were snapshotted before/after and are restored (see
Real-home note below).

## Method

1. Read `docs/CAPS_SWEEP_SLICE194.md` and followed the home-seam
   fix shape, then censused `nomorals/tools/deals.py` for every
   import-time default path, with callers for each.
2. Reproduced at base with a probe (scratch, not a test edit):
   `NM_HOME` set to a fresh tmp dir, `HOME` to a sacrificial tmp
   dir (so `expanduser("~")` never points at the real home),
   import the module fresh and drive every default path with the
   real `Database`.
3. Wrote the pin test FIRST and proved it FAILS on pristine base
   (`git archive db2e0694`, `base-wt/`, only the new test file
   copied in).
4. Fixed production at the cause, re-ran the probe (before/after),
   the deals neighbour tests (3× plain + 1× isolated, before and
   after), the commerce organ tests, the standard 9-file neighbour
   set, ruff, the census regen, and doctor.

## Census — every default in deals.py

| Site | Before (base) | Callers | Verdict |
|---|---|---|---|
| `tools/deals.py:57,59` `_build_engine()` → `os.path.expanduser("~/.nomorals")` + `"shopping.db"` when `_lazy_context.db` is None | Default ignores `NM_HOME` | Only via `_get_engine()` (the `deals` tool's scan/compare/steals/track/watchlist/check_watchlists actions, when no engine was injected via `init_deals_tool`). No test calls it with no lazy context. | **FROZEN — fixed** (`str(nm_home())`). Unset default byte-identical. |
| `tools/deals.py:87,89` `_build_hunter()` → `_os.path.expanduser("~/.nomorals")` + `"shopping.db"` when `_lazy_context.db` is None | Default ignores `NM_HOME` | Only via `_get_hunter()` (the `deals` tool's hunt/flash/deal_alerts/price_history actions, when no hunter was injected via `init_deal_hunter`); `tests/test_pass74_vault_converge.py:190` calls it with a lazy context that supplies a DB, so it never takes the default path. | **FROZEN — fixed** (`str(nm_home())`). Unset default byte-identical. |
| Shared-DB check | Both sites (and `tools/price_history.py:80,102`, slice 194) open the file literally named `shopping.db` directly under the nomorals home. It is the SAME file: under one `NM_HOME` the deals tool and the price-history tool read/write one shared shopping DB. The probe and the pin test both assert the two tools resolve to the same path. | | **Shared — stays shared.** No migration, no second file. |
| Rest of the file | No other home default: `grep expanduser|Path.home()` finds only the two sites (plus the fix comment naming the old literal). `register()` captures `_lazy_context` only; `init_deals_tool` / `init_deal_hunter` take an explicit engine/hunter. | | Clean — unchanged. |

## Probe evidence (base vs after)

Base probe `~/workspace/cap-sweep-scratch/s195/probe_before.py`
(`probe_before.txt`); after probe `probe_after.py`
(`probe_after.txt`); NM_HOME-unset check is the tail of each.
Sacrificial `HOME` + isolated `NM_HOME` throughout. Real
`Database`, collaborators mocked (as in the slice-194 pin test).

| Case | before (base) | after |
|---|---|---|
| `deals._build_engine()` | `shopping.db` created under `<sac-HOME>/.nomorals/`, nothing under NM_HOME — **`NM_HOME` ignored** | `shopping.db` under NM_HOME only, nothing under `<sac-HOME>/.nomorals/` |
| `deals._build_hunter()` (vault mocked) | `shopping.db` (+`-shm`/`-wal`) under `<sac-HOME>/.nomorals/`, nothing under NM_HOME | `shopping.db` (+`-shm`/`-wal`) under NM_HOME only |
| `price_history._build_engine()` (control, slice 194) | `shopping.db` under NM_HOME only | Same file as the deals engine's DB under NM_HOME — **the shared DB stays shared** |
| NM_HOME unset | `shopping.db` under `<fakehome>/.nomorals/` | Byte-identical: `<fakehome>/.nomorals/shopping.db` |

No post-import-move case was needed beyond the call-time shape:
both sites call `nm_home()` on every invocation, so a moved
`NM_HOME` is followed by construction — the same guarantee slice
194 proved for `price_history.py`.

## Diagnosis — the seam, and why this shape

- Both sites are function-body defaults evaluated at call time,
  not module constants: no PEP 562 `__getattr__` was needed, and
  no new lazy constant exists — the fix is `str(nm_home())` in
  place of `os.path.expanduser("~/.nomorals")` at each site, with
  `from ..core.paths import nm_home` at module top. The slice-169
  guard inventory is therefore unchanged (22 names / 17 modules)
  and its 4 tests pass as-is (inside the commerce-after run).
- `tools/` (L5) importing `core.paths` (L1) is layer-clean, same
  as slice 194; `core/paths.py` imports only `os`/`pathlib`, so
  no cycle.
- The DB is shared with `price_history.py` by filename, not by
  import: both tools open `<home>/shopping.db` independently. The
  fix keeps them on the same file under `NM_HOME` by resolving
  through the same seam — no second DB, no migration. A bare
  default previously landing in `~/.nomorals/shopping.db` now
  lands in `$NM_HOME/shopping.db`; existing files at the old
  location are not migrated (same treatment as slice 194).

## What changed

| File | Change |
|---|---|
| `nomorals/tools/deals.py` | `_build_engine` and `_build_hunter` home fallback → `str(nm_home())` (both sites); `from ..core.paths import nm_home` added at top; comments record the slice-195 fix and the shared file. (+8 / −3 lines) |
| `tests/test_gapfix_camel.py` | New `test_tools_deals_shopping_db_honours_nm_home` (mocked `Database`/`BrowserSession`/`make_naija_shopping`/`open_vault`/`AccountManager`/`NaijaDealHunter`; both builders pass `<NM_HOME>/shopping.db`; price-history builder resolves to the same file; unset → `<fakehome>/.nomorals/shopping.db`). |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,269 → **53,270** (+1 pin test), total lines 2,262,305 → **2,262,343**, `nomorals/` lines 1,472,142 → **1,472,143**; files unchanged (2,556 test files, 5,863 files, 3,280 `nomorals/` files). Date/branch → 2026-12-19 `feat/games-classes-improve-slice195`. |
| `docs/CAPS_SWEEP_SLICE195.md` | This doc. |

No `.py` file was added or removed between regen and commit.

### The new test — fail-on-base verified

The new test was run in a pristine base extraction
(`git archive db2e0694`, `~/workspace/cap-sweep-scratch/s195/base-wt`,
only the new test file copied in): it FAILS there
(`newtest_base.txt` — `assert '/…/nmhome/shopping.db' ==
'/…/fakehome/.nomorals/shopping.db'`) and PASSES after the fix
(`newtests_after.txt`, exit 0, both the deals pin and the
price-history pin).

## Before / after

### Deals neighbour tests (4 files, 3× plain + 1× isolated)

`test_gapfix_camel.py`, `test_shopping_godtier.py`,
`test_pass74_vault_converge.py`, `test_infra_organs_wiring.py`.

| | before (×3, identical) | after (×3 plain + 1 isolated, identical) |
|---|---|---|
| collected | 115 | **116** (+1 pin test) |
| passed / failed / skipped | 104 / 11 / 0 | **105 / 11 / 0 — identical failure set** |

The 11 failures are pre-existing at base, same set before and
after (verified by junitxml diff — no before-only or after-only
failures): `test_gapfix_camel` ×3 (`test_chart_deterministic`,
`test_chart_true_start_date_not_watch_date` — chart rung is `pil`,
not `matplotlib`, in this cell; `test_ensure_job_idempotent` —
fake-scheduler state), `test_infra_organs_wiring` ×2
(`test_aa34_embed_uses_its_own_capability_and_kind`,
`test_aa35_nm_why_reads_the_stack`), `test_pass74_vault_converge`
×3 (`test_finance_trade_desk_power_key_only`,
`test_finance_balances_tool_error_names_the_rule`,
`test_service_call_reports_named_error_not_typeerror`),
`test_shopping_godtier` ×3 (`FxHelperTests`:
`test_cached_value_reused`, `test_fallback_is_cached`,
`test_fallback_when_network_fails`). Untouched by this slice.
(Isolated-run note: the junitxml path `~/…` expanded against the
overridden `HOME`, so it landed under
`iso_home/workspace/cap-sweep-scratch/s195/`; copied to
`deals_after_iso.xml` — counts identical.)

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
| collected | 290 | **291** (+1 pin test) |
| passed / failed / skipped | 275 / 15 / 0 | **276 / 15 / 0 — identical failure set** |

The 15 failures are the slice-194 set, unchanged (camel ×3,
music-engine ×7, gapfix_commerce ×1
`test_tool_tax_and_products` — the registry capability gate,
pass91 ×4). Untouched by this slice.

### Neighbours — standard 9-file set (250 tests, slice 193 list)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after (plain + isolated) |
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
constant (both sites are call-time function defaults).

### Ruff on touched files

2 files (`nomorals/tools/deals.py`, `tests/test_gapfix_camel.py`):

- Before (base blobs via `git show db2e0694:` + `--stdin-filename`,
  so the repo config applies): **21 findings** on `deals.py`
  (pre-existing W293 blank-line-whitespace ×19 + SIM910 ×2, all
  outside the touched lines), **0** on `test_gapfix_camel.py`.
- After: **21 findings** on `deals.py` (same set, same lines
  shifted by the +5-line import/comment change), **0** on
  `test_gapfix_camel.py` — "All checks passed!".
- The 21 `deals.py` findings are pre-existing style debt in the
  `deals()` action dispatcher, untouched by this slice.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,269 → **53,270** (+1 pin test), test files 2,556
(unchanged), total files 5,863 (unchanged), total lines
2,262,305 → **2,262,343** (+38 counted),
`nomorals/` lines 1,472,142 → **1,472,143** (+1 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice195`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `53,269`, `2,262,305`, `1,472,142`,
`slice194` returns nothing). No `.py` file was added or removed
between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s195/nm_home_doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s195/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, ~231 s. No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 64.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–194. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s195/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy. No run resolved to the wrong checkout.

## Real-home note

The real `~/.nomorals` / `~/.devon` were snapshotted before the
work (8,682 files). The plain (non-isolated) pytest runs wrote
two failure-telemetry files into the real home —
`~/.nomorals/failures/agents.partner.json` (11:56 MST) and
`~/.nomorals/failures/agents.trial.json` (12:11 MST), both
recording `runtime_media…_harvest_play_downloads` StorageErrors
from a test exercising the runtime media mixin — and a test run
checkpointed `~/.nomorals/home/twin.db`, so its transient
`-shm`/`-wal` sidecars disappeared. Per the slice-57 lesson, the
two leaked telemetry files were moved (not deleted) to
`~/workspace/cap-sweep-scratch/s195/realhome_leaked/`; `twin.db`
itself verifies `PRAGMA integrity_check: ok` (4 tables), so the
sidecar disappearance is a clean checkpoint, not data loss.
Final diff vs the before snapshot: only the two transient
sidecar lines. Nothing else in the real home moved.

## Leftovers

- The old `~/.nomorals/shopping.db` location is **not migrated**:
  a bare default now looks under `$NM_HOME/shopping.db`; an
  existing DB at the old location stays readable via an explicit
  lazy-context DB (same treatment as slice 194).
- Ruff's 21 pre-existing findings on `deals.py` (W293 ×19,
  SIM910 ×2, all in the `deals()` dispatcher) — pre-existing
  style debt, not this slice's home-seam fix.
- The 11 pre-existing deals-neighbour failures and the 15
  pre-existing commerce failures — all pre-existing at base,
  unrelated, untouched.
- The slice-161 leftovers in this organ are now all settled:
  `store.py:46`, `tools/commerce.py::_recovery()` and `:294`,
  `tools/price_history.py` shopping DB (slice 194), and
  `tools/deals.py:59,89` (this slice).

## Files changed

- `nomorals/tools/deals.py` — `_build_engine` / `_build_hunter`
  shopping-DB home via `nm_home()`.
- `tests/test_gapfix_camel.py` — 1 new NM_HOME pinning test.
- `README.md`, `docs/SUITE_RUNTIME.md` — census regen.
- `docs/CAPS_SWEEP_SLICE195.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s195/` —
  `probe_before.py` / `probe_before.txt` (base reproduction),
  `probe_after.py` / `probe_after.txt` (after probe, incl. the
  shared-DB check and the NM_HOME-unset tail),
  `realhome_before.txt` / `realhome_after_probe_before.txt` /
  `realhome_after_probe_after.txt` / `realhome_final.txt`
  (real-home snapshots — see Real-home note),
  `realhome_leaked/` (the two leaked telemetry files, moved not
  deleted), `newtest_base.txt` / `newtest_base.xml` (pin test
  fails on base), `newtests_after.txt` / `newtests_after.xml`
  (both pins pass), `deals_before_{1,2,3}.txt/.xml` (115:
  104/11/0 ×3), `deals_after_{1,2,3}.txt/.xml` +
  `deals_after_iso.txt/.xml` (116: 105/11/0),
  `commerce_before.txt/.xml` (290: 275/15/0),
  `commerce_after.txt/.xml` + `commerce_after_iso.txt/.xml`
  (291: 276/15/0), `neighbours_before.txt/.xml` +
  `neighbours_after.txt/.xml` + `neighbours_after_iso.txt/.xml`
  (250: 249/0/1), `ruff_before.txt` / `ruff_after.txt` (21/0
  both sides), `stale_after.txt` / `stale_after.xml` (7/7),
  `regen.txt` (live census numbers), `doctor.log` (exit 0,
  ~231 s, 14 ✓ / 8 ✗), `nm_home_doctor/` (fresh doctor home),
  `iso_home/` + `iso_nmhome/` (isolated pytest homes),
  `base-wt/` (pristine-base extraction at `db2e0694` used for the
  fail-on-base check and the before runs), `tmp/` (pytest TMPDIR).
