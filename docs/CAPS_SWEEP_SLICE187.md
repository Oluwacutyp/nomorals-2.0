# Caps sweep — slice 187: the slice-186 leftover — pin down the group slots flake `test_group_quickstart_moves_estate_money_exactly`

## What this slice did

The slice-186 leftover, settled with evidence and fixed at the cause:
the group quickstart test's estate-credit enumeration omits the 3x
credit 600, and its personal-coins enumeration omits 100 — the
diamonds jackpot split the test never modelled. The diagnosis is
**class (a): the test's enumerated sets are incomplete** — 600 is a
legitimate estate credit the test fails to list, and 100 is a
legitimate personal-wallet total it fails to list. The probe below
drives the real group-quickstart path for every outcome class and
prints the true reachable sets: estate credits
**{0, 200, 400, 600, 1000, 2000, 20000}** and personal coins
**{0, 80, 100}**. The fix is test-side only — two lines in
`tests/test_slots_quickstart.py`: the credit tuple becomes
`(0, 200, 400, 600, 1000, 2000, 20000)` and the personal tuple
becomes `(0, 80, 100)`, each with a comment deriving every total
from the paytable and the jackpot split. No production code touched,
no assertion weakened (both enumerations are widened to their TRUE
sets, at the same strength — the test still proves a group table's
bet-and-spin moves estate money exactly), no test skipped or
deleted, no new test added. Classification: **test-enumeration
defect, fixed at the cause** — the settle computation and the
jackpot split are correct; the test's model of them was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s187`, base `4c302a44`
(slice 186 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s187/tmp`. All probes, loops,
scripts and logs live under `~/workspace/cap-sweep-scratch/s187/`
(`probe_group.py`, `repro_deterministic_group.py`,
`repro_loop_group.py`, `before.sh`, `after.sh`, `runs/`, `logs/`).

## Diagnosis — the estate-credit arithmetic, proven by probe

### The settle path (production code, untouched)

`SlotsGame.wager_settle` (`casino.py:1159-1192`) credits the purse
`escrow + net`, where `net = payout - bet` — so on a triple the
estate credit is the payout alone (`bet × mult`), on a two-match
it is the stake back (200), on a loss nothing (credit 0, no credit
entry at all). The purse for a group room is `_GroupWagerPurse`
(`runtime_group.py:37-77`), which journals every movement in the
group ledger via `game_wager_credit` / `game_wager_debit` — the
estate journal the test reads. `THEME_MULTS = (2, 3, 3, 5, 3, 10,
100)` (`casino.py:954`) is the same paytable slice 186 found: the
three 3x symbols are the flake — P(🍋³) + P(🍊³) + P(⭐³) = 0.2³ +
0.2³ + 0.1³ = **0.017 per spin**.

The jackpot split is the second half of the diagnosis. A diamonds
triple sets `jackpot_win` (`casino.py:1120-1121`) and the finish
hook `record_deepening_finish` (`engine.py:3667-3672`) calls
`_record_jackpot` (`deepening.py:822-840`), which feeds the spin's
contribution (`max(1, 200 // 10) = 20`) into the pot and pays the
whole pot via `store.add_coins(winner, pot, reason="jackpot:slots")`
— `store` is the engine's personal `PlayerStore`, NOT the estate.
The First Blood quest (+80, `game_quests.py:172`) is credited the
same way, through `record_game_finish` (`engine.py:3644-3660`)
passing `self.store`. So on a 💎 group triple the estate sees
exactly the 20000 payout, and the personal wallet sees 80 quest +
20 pot = 100. The test's `(0, 80)` personal enumeration therefore
has the same hole as its credit enumeration, one outcome class
further down the same path — P = 1e-6, which is why it never showed
up as a flake, but the rig proves it fails.

### The estate math per outcome (bet 200, estate seed 1000)

| Outcome | Estate credit | Personal coins | Where the rest lands |
|---|---|---|---|
| loss (all distinct) | 0 (no credit entry) | 0 | — |
| two-match (break even) | 200 | 0 | — |
| 🍒³ 2x | 400 | 80 | quest +80 |
| 🍋³ / 🍊³ / ⭐³ 3x | **600** | 80 | quest +80 |
| 🔔³ 5x | 1000 | 80 | quest +80 |
| 7️⃣³ 10x | 2000 | 80 | quest +80 |
| 💎³ 100x | 20000 | **100** | quest +80, jackpot pot +20 |

The old credit tuple `(0, 200, 400, 1000, 2000, 20000)` is missing
600; the old personal tuple `(0, 80)` is missing 100. Nothing the
old tuples list is unreachable — every listed value is a real
outcome — so unlike slice 186 there is no unreachable entry to
remove, only two missing ones to add.

### The probe (`probe_group.py`)

Two parts, both against the worktree copy (guarded by
`nomorals.__file__`):

- **Analytic:** all 7³ reel combos through `THEME_MULTS` + the
  settle rules (estate credit = escrow + net; quest +80 on a win;
  pot +20 to the personal wallet on three diamonds) → distinct
  estate credits `[0, 200, 400, 600, 1000, 2000, 20000]`,
  distinct personal coins `[0, 80, 100]`.
- **Empirical:** the exact group-quickstart entry (`/slots 200`
  via the test's own `call_game`, kind=`"group"`, the test class's
  own `setUp`) with the fair table rigged per outcome class —
  `fairness.init_table` patched to a chosen server seed, client
  seed pinned via `set_client_seed`, reels predicted through the
  real `draw_weighted` — one run per class (loss, two-match, each
  of the seven triples), printing reels, wager entries, estate
  credit, estate balance, personal coins, wallet rows, and the pot
  left over.

Every class reconciles (`balance == 800 + credit`) and the
empirical sets match the analytic sets exactly. The 💎 run is the
jackpot-split proof, recorded coin by coin: estate entries
`[(1000, 'seed funding'), (-200, 'game:slots slots bet'), (20000,
'game:slots slots payout')]` — the estate credit is exactly
20000, no pot coin in it; wallet rows `[(20, 'jackpot:slots'),
(80, 'quest:slots-generic-wins-1')]` — the 20-coin pot and the
80-coin quest both land in the personal wallet, personal = 100,
pot left = 0. On every non-💎 run the pot is left at 20: the
contribution is fed on every spin and only paid on a win.
Before the fix the probe (which reads the live tuples out of the
test file) reported: `credits missing from enumeration: [600]`,
`personal coins missing from enumeration: [100]`, nothing
unreachable on either side. After the fix: `missing: []`,
`unreachable: []` on both — both enumerations equal the true sets.

Classes (b)/(c)/(d) are excluded the slice-186 way: the spin
draws from a fresh `secrets.token_bytes(32)` fair table per room
(unseedable by the test, but the test asserts set membership, not
a specific outcome); the flake reproduces in total isolation (see
below); every credit and every personal total matches the
paytable / estate / jackpot rules exactly.

### Reproduction of the flake

- **Stochastic, before the fix** (`repro_loop_group.py`: the test
  method run fresh — new engine + DB + estate per iteration —
  300 times in one process, twice): **3 failures / 300 (1.00%)**
  in the first run, **6 failures / 300 (2.00%)** in the second
  (attribution fixed — the first run only kept the traceback's
  first line) — **9 / 600 combined (1.50%)**, consistent with the
  1.7% 3x rate. All six attributed failures are the credit
  assertion.
- **Deterministic, before the fix** (`repro_deterministic_group.py`:
  fair table rigged to a 🍋 triple, then the test method itself
  run unmodified): fails with
  `tests/test_slots_quickstart.py:254`:
  `AssertionError: 600 not found in (0, 200, 400, 1000, 2000,
  20000)`. Rigged to a 💎 triple: fails with
  `tests/test_slots_quickstart.py:260`:
  `AssertionError: 100 not found in (0, 80)` — the credit
  assertion passes (20000 is listed), the personal assertion is
  the one that fails, proving the second hole is real and in the
  same test.
- **Not a neighbour-order effect:** the test passes alone, plain,
  at head, and both deterministic rigs fail it in total isolation
  — no predecessor is needed.

## What changed

| File | Change |
|---|---|
| `tests/test_slots_quickstart.py` | The two assertions: credit tuple `(0, 200, 400, 1000, 2000, 20000)` → `(0, 200, 400, 600, 1000, 2000, 20000)` (+11 comment lines deriving each credit from `THEME_MULTS` and proving the pot is not an estate credit); personal tuple `(0, 80)` → `(0, 80, 100)` (+5 comment lines deriving 100 as quest 80 + pot 20 on a 💎 win). No production code, no other test, no other file. (+18 / −2) |

No new test was added: the bug is the old test's enumerations, not
production, so a rigged-outcome test asserting 600/100 would pass
on pristine base as well as after — it could not satisfy the
"must FAIL on base" rule for new tests. The deterministic rigs
above serve as the regression proof instead, and the widened
enumerations are themselves the guard: any future payout or
jackpot-split change that moves a total out of the true set fails
this test.

Scope kept: the clock ratchet pin, the layering file,
`test_dynamic_imports_are_frozen`, the census (no number moved —
see below), the slice-169 guard test, slices 170–186 fixes, and
every other test/file untouched. In particular the other slots
flakes and the wager flakes were not touched (see leftovers).

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 (`target_alone_before.xml`) | pass, exit 0 (`target_alone_after.xml`) |
| alone, pytest ×20 (plain) | — (not run before; the loops below are the before evidence) | **0 failures / 20 runs** (`target_x20_*.xml`) |
| alone, in-process loop ×300 | **3 failures / 300 (1.00%)**, then **6 / 300 (2.00%)** — the flake, all six attributed failures on the credit assertion | **0 failures / 300 (0.00%)** (`logs/repro_loop_after2.log`) |
| deterministic 🍋-triple rig | **FAILS** — `AssertionError: 600 not found in (0, 200, 400, 1000, 2000, 20000)` at line 254 | **passes** (0 failures) |
| deterministic 💎-triple rig | **FAILS** — `AssertionError: 100 not found in (0, 80)` at line 260 | **passes** (0 failures) |
| probe enumeration check | credits missing `[600]`, personal missing `[100]`, unreachable `[]` / `[]` | missing `[]`, unreachable `[]` on both |

Note: the first after-loop attempt was killed by infra (SIGTERM
at ~159 s, partial log, 0 FAIL lines recorded before the kill);
it was re-run to completion, 0 / 300. Both attempts are reported
honestly here; only the completed run is used as evidence.

### The file — `tests/test_slots_quickstart.py` (17 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **17 / 0 / 0** (`file_plain_before.xml`) | **17 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **17 / 0 / 0** (`file_iso_before.xml`) | **17 / 0 / 0** (`file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** (`neigh_plain_before.xml`) | **248 / 0 / 1** ×3 (`neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** (`neigh_iso_before.xml`) | **248 / 0 / 1** ×3 (`neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

The failure set is identical apart from the absence of the flake:
no failure in any neighbour run, before or after — the flake's
1.7% per-run rate means it shows in roughly one run in sixty, so
its absence here is expected and the loops + rigs above are the
real before/after evidence. Real-home churn on the plain runs is
the same four paths slices 181–186 recorded
(`failures/agency.json`, `failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` — plain
runs only; isolated runs change 0 paths); the planning journal
stays ABSENT throughout (tree 8,157 files before and after every
run).

### Ruff on the touched file

Base counts via `git show 4c302a44:<path>` piped to ruff with
`--stdin-filename`, vs the worktree file after the edit.

| File | base | after |
|---|---|---|
| `tests/test_slots_quickstart.py` | 1 (I001 import block unsorted) | 1 — identical |

The finding is pre-existing and untouched, out of scope.

### Census — no number moved

The edit adds 16 comment lines and changes two code lines in
place; the census counts non-blank, non-comment lines, so the
regen (`regen_census.py`, slice-142 one-step, `logs/regen.txt`)
prints exactly slice 186's numbers: test functions **53,265**,
test files 2,556, total files 5,863, total lines **2,261,881**,
`nomorals/` lines 1,471,867. No README / `docs/SUITE_RUNTIME.md`
change was needed (the measured date/branch there — 2026-12-19
`feat/games-classes-improve-slice185` — is still the measurement
these numbers come from). `tests/test_stale_numbers.py` passes
**7/7** after (run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s187/tmp`.

- Single attempt (`logs/doctor.log`, `logs/doctor.time`): exit code
  **0**, captured directly, 12:36:07 → 12:40:16 UTC (249 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–186. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s187/logs/doctor.log`.

## Leftovers

- **`test_open_table_rebets_and_spins` and
  `test_group_open_table_forced_win_pays_the_estate`** (the other
  named slots flakes) were not touched; both force their reels
  via `force_reels`, so their flakiness — if it recurs — has a
  different mechanism from this one and needs its own
  investigation, as instructed.
- **The wager flakes** (`test_nonwager_loss_settle_is_byte_identical`,
  `test_poker_buyin_and_quit_cashout`,
  `test_roulette_bet_escrows_and_quit_refunds`) — untouched, each
  needs its own investigation.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–186.
- **Observation, not a failure:** the loop logs show
  `StorageError: transaction was rolled back by the
  stale-transaction watchdog` lines with a logged `game finish
  failed: slots` traceback (`engine.py:2787`, `_finish_inner`
  → `settlement.mark_applied`) — the same shape slice 186
  recorded: the engine's designed settle-abort path, `_finish`
  catches it, restores the room to active, and retries (up to 3
  attempts); the affected iterations still resolved to their
  assertion outcome. It is a transient SQLite watchdog rollback
  under rapid in-process iteration, recovered by the retry;
  recorded here so a future reader of the log is not surprised.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–186's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
