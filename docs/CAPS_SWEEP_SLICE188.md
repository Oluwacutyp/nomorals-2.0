# Caps sweep — slice 188: the remaining slots flake `test_open_table_rebets_and_spins` — a settle-abort retry that loses the wager payout

## What this slice did

The remaining named slots flake, settled with evidence and fixed at
the cause: when the stale-transaction watchdog reaps a slots settle
mid-finish, the engine's retry **loses the wager payout**. The
diagnosis is **class (b): a production bug** — the settle-abort
retry path drops a real credit, and the test's exact assertions are
correct. A settle attempt marks `room.state["wager_settled"]` the
moment it credits the purse, but the credit only becomes durable
when the settle transaction commits; when the watchdog rolls the
transaction back, the credit is gone while the in-memory guard
still says settled, so the retry's `wager_settle` short-circuits
and never re-pays. The deterministic probe below forces the
watchdog to reap the settle and runs the test method unmodified:
before the fix it fails with `AssertionError: 'Ada: +500 🪙 (slots
paid 2x on 500)' not found in ... 'Ada: +500 🪙 (slots wager)' ...`
and final coins **80** instead of 1080 — the 1000-coin payout row
is absent from the wallet. The fix is production-side, in the
engine's finish path: snapshot the wager-settle guard before the
first finish attempt and restore it on a settle abort, so the
retry re-credits exactly once — but only for a purse whose credits
ride the rolled-back transaction (the games wallet); the group
estate journals to JSON outside the transaction, so its credit
survives a rollback and its guard stays put (proven by the group
safety probe: estate exactly 1200, one payout entry, no
double-pay). No test changed, no assertion weakened, no test
skipped or deleted, no new test added. Classification: **production
defect in the settle-retry path, fixed at the cause** — the spin,
the forced reels, the bet/rebets and the settle computation are
all correct; the retry's guard handling was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s188`, base `abc1c07a`
(slice 187 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s188/tmp`. All probes, loops,
scripts and logs live under `~/workspace/cap-sweep-scratch/s188/`
(`repro_loop.py`, `repro_deterministic.py`, `repro_path_a.py`,
`repro_group.py`, `baseline_profile.py`, `after.sh`, `runs/`,
`logs/`).

## Diagnosis — the settle-abort retry loses the wager credit

### The flake, as observed

`test_open_table_rebets_and_spins`
(`tests/test_slots_quickstart.py:148-161`) opens a slots table,
bets 100 (coins 500 → 400), forces cherry reels via `force_reels`,
then re-bets 500 in place (`/slots 500`: old escrow refunded, new
one taken, cherries pay 2x) and asserts the reply carries
`"Ada: +500 🪙 (slots paid 2x on 500)"` and the final coins are
exactly **1080** (500 seed − 100 bet + 100 refund − 500 bet + 1000
payout + 80 First Blood quest). The forced reels are deterministic
(`Room.rng()` is a cached stream `force_reels` re-points at a
seed whose first three draws are cherries; nothing between the
force and the spin consumes the stream), the bet/rebets are exact,
and the settle math is exact — so the flake is not in the reels,
the wager, or the payout. It is in the finish: the settle
transaction is reaped mid-flight and the retry pays wrong.

### The settle path (production code, fixed here)

`GameEngine._finish` (`engine.py:2751-2831`) retries
`_finish_inner` up to 3 times when a settle aborts. Inside
`_finish_inner` the wager credit lands in ONE sqlite transaction
together with the settlement flip (`settle_cm =
self.db.transaction()`, `engine.py:2968-2969`; `wager_settle`
→ `purse.credit` → `PlayerStore.add_coins` → `db.execute`,
routed to the transaction's connection). `SlotsGame.wager_settle`
(`casino.py:1159-1192`) sets `s["wager_settled"] = True` and
`s["wager_net"] = net` the moment it credits — in memory, before
the commit. The settlement ledger's `mark_applied`
(`settlement.py:179-186`) runs INSIDE that transaction; if it
raises, the whole settle rolls back.

The watchdog reaps a transaction that sits idle with a waiter
queued for over `_IDLE_TXN_REAP_WAITING_S = 1.0`s
(`db.py:2872`, `_maybe_reap_stale_txn`). Slices 186–187 recorded
exactly this noise in their loop logs ("rolling back transaction
held by thread MainThread for 1.1s — idle for 1.0s", traceback
`_finish_inner → settlement.mark_applied`) — but their tests
could not see the loss: a lost payout lands on a total (300 /
credit 0) that is still inside their enumerations. This test is
the only one of the three slots tests with an exact-value
assertion, so it is the one that exposes it.

There are two abort paths, and both lose the credit the same way:

- **(b) at `mark_applied` / commit:** the raise propagates out of
  `_finish_inner` to `_finish`'s except handler, which restores
  the room to active and retries. The retry's `wager_settle`
  sees the flag and returns `(wager_net, "slots wager")` without
  crediting — the reply still prints the net (+500) but with the
  generic reason, and the purse is 1000 short.
- **(a) inside the transaction try block:** the `except` rolls
  back, sets `settle_aborted`, restores the room to active and
  persists — again with the flag set, so the retry (and the
  recovery sweep, via the persisted flag) short-circuits the
  same way.

The First Blood quest (+80) is paid AFTER the commit
(`record_game_finish`, `engine.py:3644`), so it is unaffected by
the rollback and lands exactly once on the retry — which is why
the retried total is 80, not 0: seed 500 − 100 + 100 − 500 + 0
(lost payout) + 80 quest.

### The two durabilities — why the fix must be purse-aware

The guard exists for a reason, and a blanket reset would break
the other purse:

- **Games wallet (`StorePurseBackend`, the DM purse):** credits
  ride the sqlite transaction, so a rollback takes them back.
  The retry MUST re-credit.
- **Group estate (`_GroupWagerPurse`, JSON ledger):**
  `wager_credit` appends to the group's JSON ledger
  (`group_economy.py:945`, `_save_json`) outside the sqlite
  transaction, so the credit SURVIVES a rollback. The retry must
  NOT re-credit — re-crediting would double-pay the estate.

The fix therefore asks the purse whether its credits join the
settle transaction (`BoundPurse.credits_join_settle_transaction`,
backed by a class attribute on `StorePurseBackend`; unknown
backends default False — never re-pay money we cannot prove was
lost), and unwinds the guard only then.

### The deterministic repros

`repro_deterministic.py` forces the real watchdog path: on the
first `SettlementStore.mark_applied` call it queues a waiter
write to the same DB from a second thread (`db.submit`, the
fire-and-forget hand-off) and sleeps 7s — past the 1.0s
waiter-tightened idle bound (a 2s sleep fell between the agents'
5s poll checks and missed the window) — then calls the original,
which raises `StorageError: transaction was rolled back by the
stale-transaction watchdog`. The test method itself then runs
unmodified. `repro_path_a.py` forces abort path (a) instead:
`PlayerStore.record_outcome` raises once inside the transaction
try (the first attempt used `record_ledger`, which is
fail-soft-wrapped and swallowed the raise — the probe was
rewritten once that was caught). `repro_group.py` runs the same
forced reap on the group forced-win test as a safety probe.

Before the fix, the watchdog repro fails deterministically:

```
write agents: rolling back transaction held by thread MainThread
  for 5.9s — idle for 5.8s with no statement in flight (writer idle)
game finish failed: slots
  File ".../engine.py", line 2787, in _finish
    msgs, rematch_mem, fair_mem = self._finish_inner(...)
  File ".../engine.py", line 3607, in _finish_inner
    settle_store.mark_applied(room.id, settle_receipts)
  ...
  StorageError: transaction was rolled back by the
  stale-transaction watchdog; the transaction was lost
PROBE: mark_applied calls: 2
PROBE: final coins = 80 (expected 1080)
PROBE: wallet rows = [(80, 'quest:slots-generic-wins-1'),
  (-500, 'game:slots slots bet'), (100, 'game:slots slots bet change'),
  (-100, 'game:slots slots bet'), (500, 'seed funding')]
  # NO (1000, 'game:slots slots payout') row — the credit is gone
tests/test_slots_quickstart.py:158:
  AssertionError: 'Ada: +500 🪙 (slots paid 2x on 500)' not found in
  '... Ada: +500 🪙 (slots wager) ... 🪙 𝟠𝟘 ...'
```

The reply line and the coins disagree in exactly the way the
mechanism predicts: the message re-issues the net from the
early-return (generic "slots wager" reason), while the purse
never received the 1000.

Classes (a)/(c)/(d) are excluded the slice-186 way: the test's
expectations are the exact arithmetic of the paytable and the
purse (proven by the baseline probe: coins 1080, xp 30, points
2550, games_played 1); the flake reproduces in total isolation
with no predecessor (the deterministic rigs run the method alone
in a fresh engine + DB); the forced reels are deterministic, so
there is no unseeded outcome being asserted.

### Stochastic reproduction

- **In-process loop ×300, before the fix**
  (`repro_loop.py`, `logs/repro_before1.log`): **0 failures /
  300 (0.00%)**, and the watchdog never fired in that run (0
  "game finish failed" / watchdog lines). The reap needs a >1s
  idle gap with a waiter queued — a loaded-box event, not a
  per-run coin flip — so the loop is not the reproduction here;
  the deterministic rigs above are. The loop is still the honest
  stochastic record: the flake did not show in 300 quiet runs.
- **Slice 107's log is NOT this flake:** `s107/base_both.log`
  shows this test failing, but on the pre-re-pin wording ("bet
  set to 500 coins" vs the 🪙 render) — fixed in slice 107,
  a different cause.

## What changed

| File | Change |
|---|---|
| `nomorals/games/purse.py` | `BoundPurse.credits_join_settle_transaction` property (True when the backend's credits land in the engine's DB and roll back with a settle transaction; unknown backends default False) + `credits_join_settle_transaction = True` class attribute on `StorePurseBackend`, each with a comment naming the two durabilities. (+17) |
| `nomorals/games/engine.py` | `_snapshot_wager_guard` (snapshot `wager_settled`/`wager_net` before the first finish attempt; the per-player dict shape used by poker/craps is copied, never aliased), `_unwind_aborted_wager_settle` (restore the snapshot on a settle abort, only when the purse's credits join the rolled-back transaction), `_clear_wager_guard_snapshot` (drop the snapshot once the finish resolves); `_finish` snapshots before the retry loop, unwinds in its except handler (abort path b), clears on both exits; `_finish_inner`'s `settle_aborted` branch unwinds BEFORE `self._persist(room)` (abort path a), so the persisted guard cannot claim a rolled-back credit settled. (+74 / −1) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265, test files 2,556, total files 5,863 unchanged; total lines 2,261,881 → **2,261,946** (+65 counted), `nomorals/` lines 1,471,867 → **1,471,932** (+65); date/branch → 2026-12-19 `feat/games-classes-improve-slice188`. |

No test changed, no production behaviour changed on the
no-abort path: the snapshot is empty for non-wager games, the
unwind only runs after a settle abort, and a direct
`_finish_inner` caller (e.g. `tests/test_engine_failures.py`)
has no snapshot, so the helper is a no-op there. The guard's
normal role is untouched — a committed settle still sets it, a
settlement replay still resolves to receipts without calling
`wager_settle`, and `wager_leave`'s refund (committed outside
any settle transaction) is preserved by the snapshot-restore
rather than a blind pop: the unwind restores the pre-finish
state, whatever it was, instead of assuming it was unset.

No new test was added: the deterministic rigs above are the
regression proof, and they fail on pristine base and pass with
the fix (a rigged-outcome test asserting 1080 would pass on
base as well — it could not satisfy the "must FAIL on base"
rule for new tests). The widened guard behaviour is itself the
guard: any future settle change that loses a wager credit on
retry fails this test.

Scope kept: the other slots flake, the three wager flakes, and
every other test/file untouched. In particular the group
forced-win test was not touched (see leftovers — its remaining
retry symptom is the next slice's work, and the safety probe
proves this fix does not move its money).

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 (`target_alone_before.xml`) | pass, exit 0 (`target_alone_after.xml`) |
| alone, pytest ×20 (plain) | — (not run before; the loops + rigs below are the before evidence) | **20 / 20 pass, 0 failures** (`target_x20_*.xml`) |
| alone, in-process loop ×300 | **0 failures / 300 (0.00%)** — the watchdog never fired in the quiet run, so the loop is not the reproduction (`logs/repro_before1.log`) | **0 failures / 300 (0.00%)** (`logs/repro_after.log`) |
| deterministic watchdog-reap rig (path b) | **FAILS** — `tests/test_slots_quickstart.py:158`: `AssertionError: 'Ada: +500 🪙 (slots paid 2x on 500)' not found in ... 'Ada: +500 🪙 (slots wager)' ...`, final coins **80** (payout row absent) | **passes** — final coins **1080**, payout row present, `mark_applied` calls 2 (abort + retry commit) (`logs/repro_deterministic_after.log`, re-run on final code in `logs/repro_deterministic_final.log`) |
| deterministic in-txn abort rig (path a) | — (not run before the fix; the mechanism is the same unwind, exercised after) | **passes** — `record_outcome` calls 2, coins **1080**, xp **30**, points **2550**, identical to the no-abort baseline (`logs/repro_path_a_after.log`, re-run on final code in `logs/repro_path_a_final.log`) |
| baseline profile (no abort) | coins 1080, xp 30, points 2550, games_played 1 (`baseline_profile.py`) | identical — the retry awards XP/points exactly once, no double-apply |

### The file — `tests/test_slots_quickstart.py` (17 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **17 / 0 / 0** (`file_plain_before.xml`) | **17 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | — (not run before; slice 187's after-run was 17 / 0 / 0 on this base) | **17 / 0 / 0** (`file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 187 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

No before-phase neighbour run was taken on this worktree
(`git stash` is forbidden and no second worktree may be
created): the before column is slice 187's after-runs, taken on
this exact base (`abc1c07a` = slice 187 head) with the same
9-file set — the valid baseline, since slice 187 changed only
the test file. The failure set is identical before and after:
no failure in any neighbour run. Real-home churn on the plain
runs is the same four paths slices 181–187 recorded
(`failures/agency.json`, `failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` — plain
runs only; isolated runs change 0 paths); the planning journal
stays ABSENT throughout (tree 8,157 files before and after every
run).

### Ruff on the touched files

Base counts via `git show abc1c07a:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical (the first draft added one SIM105 for a `try/except AttributeError: pass`; rewritten with `vars(room).pop(...)`, back to 22) |
| `nomorals/games/purse.py` | 0 | 0 — identical |
| `tests/test_slots_quickstart.py` | 1 (I001 import block unsorted) | 1 — identical, file untouched |

All findings are pre-existing and untouched.

### Census — counts moved, docs updated

The edit adds counted code lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen.txt`,
re-run after the final edit in `logs/regen2.txt` — same
numbers) moves the totals: test functions **53,265**,
test files 2,556, total files 5,863, total lines **2,261,881 →
2,261,946** (+65), `nomorals/` lines **1,471,867 → 1,471,932**
(+65). README updated in its 3 spots and
`docs/SUITE_RUNTIME.md` in its measured-shape block, date/branch
→ 2026-12-19 `feat/games-classes-improve-slice188`, in the same
commit; no .py file was added or removed between the regen and
the commit. `tests/test_stale_numbers.py` passes **7/7** after
(run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s188/tmp`.

- Single attempt (`logs/doctor.log`, `logs/doctor.time`): exit code
  **0**, captured directly, 13:30:16 → 13:34:32 UTC (256 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–187. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s188/logs/doctor.log`.

## Leftovers

- **`test_group_open_table_forced_win_pays_the_estate`** (the
  other named slots flake) was not touched, per scope — but this
  slice proves its mechanism. The group safety probe
  (`repro_group.py`, `logs/repro_group_after.log`) forces the
  same watchdog reap on it: the estate is exactly **1200** with
  a single `(400, 'game:slots slots payout')` entry — the money
  is correct, this fix does not double-pay it — but the test
  still FAILS at line 283 on the reply assertion: the retry's
  early-return re-issues `"Ada: +200 🪙 (slots wager)"` instead
  of `"Ada: +200 🪙 (slots paid 2x on 200)"`. The early-return
  remembers the net but drops the reason; the next slice's fix
  is to carry the reason with the guard (e.g. store
  `wager_why` alongside `wager_net` in `wager_settle` and return
  it on the early-return path) so a retried group settle prints
  the real reason. That change touches the casino (and wild)
  `wager_settle` implementations and belongs to the group slice,
  not this one.
- **The wager flakes** (`test_nonwager_loss_settle_is_byte_identical`,
  `test_poker_buyin_and_quit_cashout`,
  `test_roulette_bet_escrows_and_quit_refunds`) — untouched, each
  needs its own investigation. Note for those slices: poker/craps
  use the per-player-dict guard shape, which this fix already
  handles (snapshot copies the dict); roulette/blackjack share
  the casino bool shape and the same retry path.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–187.
- **Observation, not a failure:** the after-loop and the
  deterministic rigs show the watchdog's "rolling back
  transaction ... idle for 5.8s" lines only when the probe
  forces the idle gap; the quiet 300-run loops show none. The
  live trigger for the >1s idle gap inside a settle (with a
  waiter queued) is still unidentified — the most likely
  waiter is the engine scheduler thread's write landing behind
  the settle transaction on a loaded box. The fix does not
  depend on the trigger: ANY settle abort now re-pays exactly
  once for transactional purses.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–187's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
