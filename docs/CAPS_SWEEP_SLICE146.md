# Caps sweep — slice 146: slice-122 leftover, `test_default_on_auto_activates`

## What this slice did

Slice 122 recorded one pre-existing failure in its own-test set (150
tests, 149/1/0): `test_power_default.py::TestPowerDefaultOn::test_default_on_auto_activates`
— "`agents/power.py` owner-seal mode audit on `FakeDB` with no
`insert`". This slice closes it.

The diagnosis, proven with a probe before any edit: **the test's
fixture was wrong, production was right.** The audit path writes
through `append_chained` (`nomorals/storage/hashchain.py`), which
requires the `db.insert(table, fields)` seam — a first-class seam of
the real `Database` (`storage/db.py:1397`). The test's `FakeDB`
modeled only the older `execute`/`query_one` surface and had no
`insert`, so every audit write degraded to a logged warning and the
row was silently dropped (by design: `_audit` must never break a
reply). The fix gives the fake the `insert` seam, recording
`audit_log` rows in the same bind-params shape `execute()` used to
record, so `audit_actions()` works unchanged. The test's assertion
is kept exactly as written.

No production code touched, no new test added (the existing test
already fails on base and passes after — it IS the pin, so the test
count stays 150 and the census is untouched), no other pin/test
touched. The target test now passes and every neighbour set is
identical before/after except the known slots flake, which passes
alone.

Worktree `~/workspace/nomorals-2.0-gc-s146`, base `c82d57ec` (slice
145 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe).
`TMPDIR=~/workspace/cap-sweep-scratch/s146/tmp`.

## Method

1. Read `docs/CAPS_SWEEP_SLICE122.md` (the failure as recorded), the
   test (`tests/test_power_default.py:58-66`), the `FakeDB` it uses
   (`:9-35`), and the production path (`nomorals/agents/power.py`
   `_audit` `:105-148`, `_auto_activate` `:297-316`,
   `power_mode_for` `:433-444`) before deciding anything.
2. Reproduced the failure alone at base and ran a minimal probe of
   the owner-seal audit path with the test's own fixture
   (`probe_base.py`, log `probe_base.txt`) — the probe, not the
   failure text, is the evidence for the decision below.
3. Gave the fake the missing seam and re-ran everything (target
   alone, its file, the slice-122 own-test set, the 9-file neighbour
   set, ruff, doctor).

## Diagnosis, with probe evidence

The test, at base (`tests/test_power_default.py:59-66`):

```python
def test_default_on_auto_activates(self):
    ctx = make_context()
    power = power_mode_for(ctx)
    self.assertTrue(power.active)
    self.assertEqual(power.unlocked_by, "default")
    self.assertIn("power.auto_activate", ctx.db.audit_actions())
    # unlimited: caps removed
    self.assertEqual(ctx.settings.partner.max_proactive_dm_per_day, 0)
    self.assertEqual(ctx.settings.partner.autonomy_mode, "auto")
```

The baseline failure, reproduced alone (`target_before.txt`):

```
tests/test_power_default.py:64: AssertionError
AssertionError: 'power.auto_activate' not found in []
WARNING  nomorals.agents.power:power.py:148 power-mode audit failed:
'FakeDB' object has no attribute 'insert'
```

Note the failure shape: the first two assertions pass — the
activation itself works — and only the audit assertion fails, with
the warning naming the missing attribute. The probe
(`probe_base.py`, log `probe_base.txt`, run at base against the
worktree copy) pins the cause to one seam:

| Check (pristine base) | Result |
|---|---|
| `FakeDB` has `insert` | `False` |
| `FakeDB` has `query` | `False` |
| real `Database` has `insert` | `True` (`storage/db.py:1397`, `insert(table, values: dict) -> int`, itself built on `execute`) |
| `append_chained(FakeDB, "audit_log", {...})` | `AttributeError: 'FakeDB' object has no attribute 'insert'` |
| `power_mode_for(ctx)` → `power.active` / `unlocked_by` | `True` / `"default"` — activation succeeds |
| `ctx.db.audit_actions()` after activation | `[]` — the row was dropped |
| `ctx.db.audit` rows recorded | `0` |

The call chain: `power_mode_for` → `_auto_activate` → `_audit(
"power.auto_activate", ...)` → no `db_agent` on the test context,
so the fallback runs `append_chained(db, "audit_log", {...})`
(`agents/power.py:138`). `append_chained`
(`storage/hashchain.py:253-274`) first calls `_link`, which calls
`_table_is_chained` — that probes via `db.query("PRAGMA
table_info...")`, and the `FakeDB` has no `query` either, but the
probe failure is caught inside `_table_is_chained` (`:188-189`:
"a failed probe is a missing table"), so it returns `False` and
`_link` returns `None` — the unchained plain-insert path. That
path calls `db.insert(table, fields)` (`:265`), which the fake
does not have, so it raises `AttributeError`. `_audit` catches it
(`:147-148`, "audit must never break a reply") and logs the
warning — the audit row is silently dropped and the test's
`assertIn` fails on the empty list.

Which side is wrong? The fake. Three facts decide it:

1. **`insert` is the production contract.** `append_chained`'s
   docstring states it plainly: "an insert failure raises exactly
   as the plain `db.insert` would — the caller decides what a
   failed audit write means." The real `Database.insert` exists
   and is the seam every hash-chained audit write goes through
   (proven live by `test_journal_hashchain.py`'s
   `test_direct_append_chains_audit_log` on the real DB). The
   fake simply never modeled it.
2. **The fake is stale, not the production path.** The fake's
   `execute` still handles `"audit_log"` SQL by appending params
   — the shape of the older audit path that wrote raw SQL. The
   production audit moved to `append_chained` → `insert`; the
   fake's `execute` branch is now dead for audits (nothing in the
   current `_audit` issues `execute` with `audit_log` SQL), and
   its `audit_actions()` reader (`[p[3] for p in self.audit]`)
   only ever sees rows if some seam records them.
3. **Production degrades exactly as documented.** `_audit`
   catching the failure and warning is the module's own invariant
   ("Every unlock/lock/auto-activation is written to `audit_log`"
   is the goal; "the audit must never break a reply" is the
   fallback). Nothing in production asserts the audit landed, and
   the activation itself is unaffected — `active` is `True`,
   `unlocked_by` is `"default"`. There is no production bug to
   fix: no missing guard (the guard exists and fired), no wrong
   DB call (the call is the contract).

The missing `query` is NOT a second defect: `_table_is_chained`
treats a failed probe as "not chained", which is the correct
outcome for this fixture (an unmigrated table degrades to a plain
insert — the same degradation `append_chained` documents). No
`query` was added.

The audit is supposed to run in this test's configuration: the
test asserts it, the module docstring promises it ("the
auto-activation is audited like any unlock"), and no mode/flag
opts it out. The only thing missing was the fixture seam.

Other tests using the same `FakeDB`: it is defined only in
`test_power_default.py` and used by all 6 tests in the file. Only
`test_default_on_auto_activates` asserts `audit_actions()`; the
other five pass at base because their audits degrade to the same
silent warning without an assertion on the row. No other test file
defines a `FakeDB` with an `insert` for this path (tree-wide grep:
no `def insert` in any `tests/test_power*.py`), and the other
power files' fakes never assert audit rows, so this is the only
place the missing seam bites.

## What changed

| File | Change |
|---|---|
| `tests/test_power_default.py` | `FakeDB.insert(table, values)` added (18 lines incl. comment); no assertion changed, no other edit. |
| `docs/CAPS_SWEEP_SLICE146.md` | This doc. |

No production file was touched (`git status` shows only the test
file plus this doc). No shim, no duplication, no behaviour change.
No new test added, so the census is untouched (no regeneration
needed) and the test count stays 150.

### The fix

`FakeDB.insert` records `audit_log` rows in the same bind-params
shape `execute()` used to record — a 7-tuple in the real
`Database.insert` column order (`id, ts, actor, action,
capability, decision, detail`, dict order from `_audit`'s fields)
— so `audit_actions()` (`p[3] == action`) keeps working
unchanged. Non-audit tables return `1` without recording (out of
this fake's scope); the return value mirrors the real contract
(`insert` returns an int rowid).

## Before / after

### Target test alone

| | before (base `c82d57ec`) | after |
|---|---|---|
| `test_default_on_auto_activates` | **FAIL** — `AssertionError: 'power.auto_activate' not found in []`, warning `power-mode audit failed: 'FakeDB' object has no attribute 'insert'` | **PASS** |

### `tests/test_power_default.py` (6 tests)

| | before | after |
|---|---|---|
| passed / failed / skipped | 5 / **1** / 0 | **6 / 0 / 0** |

The 1 failure was the target; nothing else moved.

### Own test files of the touched modules (8 files, junitxml)

`test_power.py`, `test_power_command_seal.py`,
`test_power_default.py`, `test_power_lease_fencing.py`,
`test_power_monitor_failures.py`, `test_power_scheduler_failures.py`,
`test_power_sweep.py`, `test_hardware_mesh_standalone.py` — the
slice-122 own-test set, 150 tests.

| | before | after |
|---|---|---|
| collected | 150 | 150 |
| passed / failed / skipped | 149 / **1** / 0 | **150 / 0 / 0** |

The 1 failure was the target; the after-run is green. (The
after-run took ~6 min vs ~2 min before — a concurrent slice's
pytest was running on the same cell; the process was alive and
consuming CPU throughout, not hung.)

### Neighbours (9 files, 249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py` — the slice 136–145 set.

| | before | after |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | 249 / 0 / 1 | 248 / **1** / 1 |
| failure | — | `test_slots_quickstart.py::SlotsQuickstartDmTests::test_open_table_rebets_and_spins` |

The after-run failure is the known slots flake, not a slice
effect: it **passes alone** at this head (`slots_flake_alone.txt`,
`.` in ~7 s), it passed in this slice's before-run, and slices
116/120 recorded the same test failing in combined runs and
passing alone at base. My change touches only
`test_power_default.py`'s `FakeDB`, which the slots test never
imports. Neighbours are otherwise identical.

### Probes (worktree copy verified on every probe)

Probe after (`probe_after.txt`, same script as the base probe):

- `FakeDB` has `insert`: `True` (`query` still `False` — not
  needed, see diagnosis).
- `append_chained` on `FakeDB`: **OK (row recorded)** — was
  `AttributeError`.
- `power_mode_for(ctx)` → `active` `True`, `unlocked_by`
  `"default"`, `audit_actions()` `['power.auto_activate']`, 1 audit
  row — was `[]` / 0 rows. No `power-mode audit failed` warning.

### Ruff on touched files

- Before: **1 error** (`F401` — pre-existing unused `PowerMode`
  import at `test_power_default.py:6`, untouched by this slice).
- After: **1 error, identical code** (same `F401`, same line).
- No production file touched, so nothing else ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s146/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s146/tmp`.

- Exit code: **0**, single attempt, ~309 s (~5.2 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 80.0GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–122.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s146/doctor.log`.

## Leftovers

- `test_dynamic_imports_are_frozen` — untouched by this slice (a
  separate item; the layering sweep's remaining debt).
- `test_no_upward_imports` / `test_16_layering_green` — untouched;
  the remaining class-(b) violations are other slices' work.
- `test_stale_numbers.py` — untouched; no test was added or removed,
  so the census counts are unchanged.
- The pre-existing `F401` unused `PowerMode` import in
  `tests/test_power_default.py:6` — left as-is (out of scope for a
  one-test fixture fix).
- The `FakeDB.execute` `"audit_log"` branch is now dead for audits
  (nothing in the current `_audit` issues `execute` with
  `audit_log` SQL) — left in place as harmless; removing it would
  widen the diff for no gain.
- The slots flake
  (`test_open_table_rebets_and_spins`) — known, passes alone, not
  a slice effect; needs the flake's own investigation if it ever
  has to go green in combined runs.

## Files changed

- `tests/test_power_default.py` — `FakeDB.insert` added (18 lines).
- `docs/CAPS_SWEEP_SLICE146.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s146/` —
  `target_before.txt` (FAIL, exact assertion + warning),
  `target_after.txt` (PASS),
  `file_before.xml` / `file_before.txt` (6: 5/1/0),
  `file_after.xml` / `file_after.txt` (6: 6/0/0),
  `owntests_before.xml` / `owntests_before.txt` (150: 149/1/0),
  `owntests_after.xml` / `owntests_after.txt` (150: 150/0/0),
  `neighbours_before.xml` / `neighbours_before.txt` (249: 249/0/1),
  `neighbours_after.xml` / `neighbours_after.txt` (249: 248/1/1,
  slots flake),
  `slots_flake_alone.txt` (flake passes alone),
  `probe_base.py` / `probe_base.txt` (base probe: `insert` missing,
  `append_chained` raises, audit `[]`),
  `probe_after.txt` (after probe: row recorded,
  `['power.auto_activate']`),
  `ruff_before.txt` / `ruff_after.txt` (1 pre-existing `F401`,
  identical),
  `doctor.log`, `nm_home/` (fresh doctor home), `tmp/` (pytest
  TMPDIR).
