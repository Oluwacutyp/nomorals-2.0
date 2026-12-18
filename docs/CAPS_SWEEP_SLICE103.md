# Caps sweep — slice 103: `ambitious -> nomorals.limits` (slice-99 leftover)

## What was broken

`tests/test_layering.py` failed at base `8cdd2d3c` (slice 102) with three
failing tests; two of them named one defect:

- `test_missing_imports_are_frozen` — `nomorals.games.games.ambitious ->
  nomorals.limits`: "new imports of nonexistent modules — fix the import
  instead of grandfathering it".
- `test_no_upward_imports` — `ValueError: import of nonexistent module
  'nomorals.limits': no 'limits' package or module under nomorals/`.

The third failing test, `test_dynamic_imports_are_frozen`, is a different
cause (see Leftovers).

## Diagnosis

`nomorals/games/games/ambitious.py:302`, inside
`WorldGame._upgrade_cap`:

```python
from ...limits import upgrade_max as _upgrade_max
```

From package `nomorals.games.games`, three dots resolve to `nomorals`,
so this imports `nomorals.limits` — a module that does not exist
(`ls nomorals/limits.py`: no such file). The name is real, and lives in
`nomorals/games/limits.py:111`:

```python
def upgrade_max() -> int:
    """Most upgrade levels per building (default 3). ... 0 = uncapped upgrades."""
    return int(_resolve("NM_GAMES_UPGRADE_MAX", 3,
                        what="most upgrade levels per building"))
```

`NM_GAMES_UPGRADE_MAX` is already registered (via `_resolve` →
`register_cap`, `nomorals/games/limits.py:44-46`) and mapped in
`nomorals/core/config.py:3474` (`"direct:nomorals/games/limits.py"`),
so no registry work was needed. `upgrade_max` is also already pinned
by `tests/test_caps_slice6.py:224-227` (default 3, env `0` → 0).

The second limits import in the same file, `:1612`
(`from ..limits import arena_house_power_cap`), is correct:
`..` from `nomorals.games.games` is `nomorals.games`, and
`arena_house_power_cap` is defined in `nomorals/games/limits.py:50`.
Left alone.

This was a live runtime defect, not just a layering complaint: the
import is function-local, so `import ambitious` succeeded, but every
`upgrade <name>` move and every `upgrade:` quest effect raised
`ModuleNotFoundError: No module named 'nomorals.limits'`, which the
engine caught and answered as "world errored on that move". At base,
`tests/test_world_prosperity.py` had 5 failures, 2 of them this error
(`test_upgrade_improves_yield`,
`test_upgrade_cap_and_engineering`).

## What changed

`nomorals/games/games/ambitious.py` — two lines, production side only.
No test rules changed, no shim created, no new limit invented.

1. `:302` — re-pointed to the module that defines the name, using the
   convention every neighbouring games module uses (`.limits` from
   `nomorals/games/*`, `..limits` from `nomorals/games/games/*`):

   ```python
   from ..limits import upgrade_max as _upgrade_max
   ```

2. `:993` — a second defect in the same path, exposed by fixing the
   import. `_upgrade_cap` returns `None` for "uncapped" (knob `0`),
   and the `_apply_effect` path (`:844`) already handled `None`
   (`new_level if cap is None else min(cap, new_level)`), but the
   `upgrade <name>` move path did `if level >= cap:`, which raises
   `TypeError: '>=' not supported between instances of 'int' and
   'NoneType'` when the knob is 0. Probed live before fixing (farm
   upgrade with `NM_GAMES_UPGRADE_MAX=0` errored on all 6 attempts);
   after the fix the same probe reaches level 6. The fix:

   ```python
   if cap is not None and level >= cap:
   ```

   Default (3), custom cap, engineering → 5, and 0 = unlimited are
   all preserved: `_upgrade_cap` itself is untouched, and the
   re-pointed `upgrade_max()` returns exactly the values the old
   (never-working) import was documented to return.

New test: `tests/test_caps_slice103.py` (3 tests) — `_upgrade_cap`
reads the games-limits knob live (default 3, env 5 → 5, env 0 →
`None`, engineering → 5 regardless of knob), the real upgrade move
respects a custom cap of 5 ("max level (5)"), and the real upgrade
move with `NM_GAMES_UPGRADE_MAX=0` sails past 3 to level 6 with no
"errored on that move".

## Before / after

Worktree `~/workspace/nomorals-2.0-gc-s103`, base `8cdd2d3c`,
venv `~/.venv-s10` (verified `nomorals.__file__` is the worktree
copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s103/tmp`.

### `tests/test_layering.py` (8 tests)

| test | before | after |
|---|---|---|
| `test_missing_imports_are_frozen` | FAIL (`ambitious -> nomorals.limits`) | PASS |
| `test_no_upward_imports` | FAIL (`ValueError` on `nomorals.limits`) | FAIL — now runs to completion and reports **81 pre-existing upward-import violations** (see Leftovers); the `nomorals.limits` edge is gone |
| `test_dynamic_imports_are_frozen` | FAIL (6 new dynamic imports) | FAIL — identical 6 (see Leftovers) |
| other 5 tests | PASS | PASS |

Before: 5 passed / 3 failed. After: 6 passed / 2 failed. The one
fixed violation dropped exactly the two failures it caused; the
remaining two failures are different-cause leftovers.

### Neighbours (agency + fix17 + batchb)

Before: 126 collected, 122 passed / 4 failed.
After: 126 collected, 122 passed / 4 failed — **identical failure
names** (diffed by name, not just counts):

- `tests/test_agency_adapters_proactive.py::test_shift_job_idempotent_and_stale_replaced`
- `tests/test_fix17_weaknesses.py::test_3_settings_carry_location_defaults`
- `tests/test_fix17_weaknesses.py::test_9_boomplay_search_live`
- `tests/test_fix17_weaknesses.py::test_16_layering_green` — still
  fails because it shells out to the full `tests/test_layering.py`,
  which still has the 2 leftover failures above. (Slice-102 numbers
  re-measured: the three neighbour files are 115 collected,
  111 passed / 4 failed; batchb is 11 collected, 11 passed.)

Zero new failures.

### `tests/test_world_prosperity.py`

Before: 5 failed (2 `ModuleNotFoundError: No module named
'nomorals.limits'` on the upgrade tests + 3 pre-existing settlement
failures, see Leftovers). After: 3 failed — the 2 upgrade tests pass;
the 3 settlement failures are unchanged.

### New test `tests/test_caps_slice103.py` — fail-on-base

Shown failing on the pristine base (production file reverted via
saved patch, then re-applied) — all 3 fail with
`ModuleNotFoundError: No module named 'nomorals.limits'` at
`ambitious.py:302`. After the fix: 3 passed.

### Ruff on touched files

- `tests/test_caps_slice103.py`: clean (`ruff check` + `ruff format
  --check` pass; one `F401` unused `pytest` import fixed during the
  slice).
- `nomorals/games/games/ambitious.py`: `ruff check` 5 errors before,
  5 after — identical pre-existing set (SIM102 :527, F841 :631,
  B007 :756 ×2, SIM108 :2272), none on the touched lines.
  `ruff format --check` fails on the whole file before and after
  (pre-existing style drift across the entire 3,900-line file); not
  reformatted — that would be a whole-file rewrite outside this slice.

## Repo-wide broken-limits-import survey

Grep for `from ...limits` / `from ....limits` /
`from nomorals.limits` / `import nomorals.limits` across the repo:

- `nomorals/games/games/ambitious.py:302` — BROKEN, fixed here
  (`...limits` → `nomorals.limits`).
- `nomorals/craftlibs/ai/spec/check.py:18` and
  `nomorals/craftlibs/ai/spec/template.py:13` — CORRECT, left alone:
  from package `nomorals.craftlibs.ai.spec`, `...limits` is
  `nomorals.craftlibs.limits`, which exists, and the imported names
  (`max_models`, `max_path_bytes`, `max_rendered_bytes`) are all
  defined there (`nomorals/craftlibs/limits.py:97,109,127`).
- No absolute `from nomorals.limits` / `import nomorals.limits`
  anywhere in the repo.
- All other games limits imports resolve correctly: `.limits` from
  `nomorals/games/*` (e.g. `math_commands.py`, `npc.py`,
  `telemetry.py`), `..limits` from `nomorals/games/games/*`
  (`ambitious.py:1612`), and `...core.limits` / `....core.limits`
  from the deeper games packages (`arcade.py`, `cards.py`,
  `case_bank/*`, `laser/constants.py`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s103/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s103/tmp`.

- Exit code: **0**, single attempt, ~241 s (~4 min).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 93.5GB free`, python 3.12.3.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks; optional packages
  (`yt_dlp`, `torch`, `transformers`, `huggingface_hub`, `peft`)
  and binaries (`yt-dlp`) absent with documented fallbacks.
- Section tallies: 14 ✓ / 8 ✗. The 8 ✗ are all
  "not provisioned/installed on this machine yet — provisions on
  demand" items (php-web, temurin-jdk, ghidra-headless, unblob,
  binwalk, tshark, frida, gdb), not failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s103/doctor.log`.

## Leftovers (different cause — not fixed in this slice)

1. **`test_layering.py::test_no_upward_imports` — 81 upward-import
   violations**, previously masked: on base the scan aborted with
   `ValueError` on `nomorals.limits` before it could report them;
   after the fix it completes and reports 81. None is a wrong
   limits-import path; all are genuine layering debt (a lower layer
   importing a higher one), e.g.:
   - `agency/sourcehealth.py:385` (L3) imports
     `nomorals.autonomy.knobs` (L5)
   - `agents/partner/runtime_meta.py:4457` (L5) imports
     `nomorals.cmdline.dispatch` (L7)
   - `agents/partner/runtime_system.py:6369` (L5) imports
     `nomorals.builders` (L7)
   - `cognition/surfaces.py:177,427,476,483,490` (L3) imports
     `nomorals.agents.upgrade_queue` / `nomorals.autonomy.weakness` /
     `nomorals.missions.golden` / `nomorals.agents.improvement` (L5)
   - `training/run_plan.py:235`, `training/brain_tools.py:126,152`
     (L3) imports `nomorals.self_improvement` /
     `nomorals.agents.cognition` (L5)
   - `tools/*` (L4) → L5/L6 (`nomorals.integrations`,
     `nomorals.sync`, `nomorals.stream.*`, `nomorals.power.*`, …)
   Full list (81 lines): `~/workspace/cap-sweep-scratch/s103/upward_violations_after.txt`.
   A layering-debt slice of its own; fixing 81 cross-cutting imports
   is out of scope for a one-defect slice.
2. **`test_layering.py::test_dynamic_imports_are_frozen` — 6 new
   dynamic imports**, identical before and after:
   `nomorals/characters/store.py` → `nomorals.core.paths`,
   `nomorals/media/synth_backend.py` → `nomorals.core.paths`,
   `nomorals/finance/standalone.py` → `..connectors.{...}`,
   `nomorals/identity/service.py` →
   `nomorals.scheduler.unified_scheduler`,
   `nomorals/tools/ta.py` → `nomorals.connectors.registry`,
   `nomorals/visuals/standalone.py` → `.{...}`. Ratchet review, not
   a wrong import path.
3. **`tests/test_world_prosperity.py` — 3 settlement failures**,
   identical before and after: `coin_payout_from` regexes for
   `+(\d+) coins (...)` but quit messages now render `+25 🪙
   (draw)` — a message-format/test-regex mismatch, unrelated to the
   limits import.
4. **Neighbour leftovers** (unchanged): `test_shift_job_idempotent_and_stale_replaced`,
   `test_3_settings_carry_location_defaults`,
   `test_9_boomplay_search_live` — pre-existing, not touched.
