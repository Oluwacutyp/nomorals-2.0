# Caps sweep — slice 190: the roulette quit-refund flake `test_roulette_bet_escrows_and_quit_refunds` — a wager credit that fails transiently and is swallowed/deferred instead of aborting the settle

## What this slice did

The remaining named roulette flake, settled with evidence and
fixed at the cause — twice over. The first pass found the
**loss** side: when the quit-refund credit fails transiently
inside the settle — a routed write that times out against a held
writer, or a profile read that fails — the settle **commits with
the refund silently lost**. The diagnosis is **class (b): a
production bug** — the settle-abort retry path that slices 188–189
built never fires, because the failure never reaches it: the
credit is swallowed or deferred before any abort can happen. The
deterministic probes below force each failure shape and run the
test method unmodified: before the fix all three fail with
`AssertionError: 90 != 100` at line 247 — the card still prints
"roulette bet refunded — table closed" while the purse sits 10
short and the refund row is absent from the wallet. The fix is
production-side, in the purse and the engine's finish path: a
wager credit is now exactly-once-or-loud (it lands in the caller's
transaction or raises — it never drifts to a background replay
thread), and a `wager_settle` failure inside the atomic settle
aborts the settle (rollback + guard unwind + retry) instead of
substituting "wager held" and committing. No test changed, no
assertion weakened, no test skipped or deleted, no new test added.
Classification: **production defect in the settle-failure path,
fixed at the cause** — the bet, the escrow, the quit and the settle
computation are all correct; the credit-failure handling was wrong.

The after-loop then caught the **double-pay** side of the same
hole, and it is fixed in the same slice: with the loss fixed, the
loop failed twice at `AssertionError: 110 != 100` — a second
refund of 10 with only ONE refund row in the wallet. The cause is
a second class-(b) production defect in the same settle path:
a `record_outcome` / `add_xp` write that fails inside an aborted
settle attempt is deferred to a background replay thread, and the
replay lands in the abort→retry window — persisting a captured
profile snapshot that already contains the aborted attempt's
(rolled-back) wager credit, with no wallet row — so the retry's
credit pays it a second time, and the outcome/XP land twice as
well (xp 24, points 20). The fix extends exactly-once-or-loud to
the settle's other writes: inside the atomic settle,
`record_outcome` and `award_xp`/`add_xp` raise instead of
deferring, so a failed write aborts the attempt and the retry
re-applies everything exactly once. The two halves are one fix
with one principle: **inside the atomic settle, a write either
lands or the attempt aborts — nothing ever drifts to a background
replay thread, because a replayed write escapes the transaction
that was supposed to contain it.**

Worktree `~/workspace/nomorals-2.0-gc-s190`, base `8d46de31`
(slice 189 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s190/tmp`. All probes, loops,
scripts and logs live under `~/workspace/cap-sweep-scratch/s190/`
(`repro_roulette.py`, `repro_path_a.py`, `repro_loop.py`,
`repro_loop_instrumented.py`, `repro_swallowed_credit.py`,
`repro_defer_read.py`, `repro_defer_write.py`,
`repro_double_pay.py` (C4, fake mark_applied timeout — passes,
the rollback works when the writer is idle),
`repro_double_pay_c6.py` (combined C6 rig),
`repro_double_pay_c6coins.py` (C6 coins split),
`repro_double_pay_c6xp.py` (C6 XP split),
`repro_slots_personal.py`, `repro_slots_group.py`,
`repro_reasons.py`, `baseline_profile.py`, `after_neigh.sh`,
`after_neigh2.sh`, `runs/`, `logs/`).

## Diagnosis — the credit fails, the settle commits anyway

### The flake, as observed

`test_roulette_bet_escrows_and_quit_refunds`
(`tests/test_wager_integrity.py:234-247`) seeds 100 coins, opens a
DM roulette table, bets red (`/bet red`: 10 escrowed, coins 90),
quits, and asserts the card carries `"roulette bet refunded —
table closed"` and the coins are exactly **100**. The bet and the
refund arithmetic are exact, and the card line is the reason the
settle returns — so a failure that keeps the reason but loses the
money fails only the second assertion, at line 247.

### What slices 188–189 already covered — and what they did not

The watchdog-reap rigs from slices 188–189 were re-run first, and
both pass on this base:

- **Reap at `mark_applied` (path b)** (`repro_roulette.py`):
  the watchdog is forced to reap the settle transaction at the
  flip; the retry re-credits and the test **passes**
  (`logs/repro_roulette_before.log`).
- **In-transaction abort at `record_outcome` (path a)**
  (`repro_path_a.py`): the raise inside the transaction try
  rolls the settle back; the retry re-credits, coins **100**,
  single refund row (`logs/repro_path_a_before.log`).

Both abort paths are covered because a reap moves the writer
generation, so the next routed write raises and the settle aborts.
The hole is a failure that moves NO generation: a routed
read/write that times out against a held writer (the `_finish`
bound is 0.5s). Three shapes, one root — a wager credit that does
not land synchronously is handled by swallow/defer instead of by
the settle's abort+retry:

- **C1 — the credit raises, the purse swallows it.**
  `BoundPurse.credit` caught every exception and returned 0, so
  `RouletteGame.wager_settle` set `wager_settled` as if paid and
  the settle committed. Proven by `repro_swallowed_credit.py`
  (patch `PlayerStore.add_coins` to raise a timeout-style
  `StorageError` once, only for the refund credit): before the
  fix it fails at line 247, coins **90**, wallet rows
  `[(-10, 'game:roulette roulette bet'), (100, 'seed funding')]`
  — no refund row, ever.
- **C2 — the credit's profile read fails, the credit defers.**
  `PlayerStore.add_coins` on a `_read_failed` profile enqueues a
  background replay and returns as if it landed. Proven by
  `repro_defer_read.py` (patch `Database.query_one` to raise on
  the ID-keyed `game_players` read inside `wager_settle`, kept
  failing across `get`'s create + re-read, replay delayed 2s so
  the assertion cannot win the race): before the fix it fails at
  line 247, coins **90**, refund row absent — and 2s later the
  coins are **100** with the single refund row, i.e. the money
  arrives after the assertion. A race the test can lose.
- **C3 — the credit's profile write fails, the credit defers —
  and is then dropped as stale.** `_write_once` returns False on
  any exception and `_write` defers to a background replay; the
  replay's staleness guard (M-4) sees that the settle's later
  `record_outcome` write landed with a newer `updated_at` and
  drops the credit as superseded. Proven by
  `repro_defer_write.py` (patch `_write_once` to return False
  once for the refund upsert): before the fix it fails at line
  247, coins **90**, refund row absent — and still **90** 2s
  later. Permanent loss, not a race: the replay thread exits
  having dropped the write, silently.

### The double-pay the after-loop caught (C6)

With C1–C3 fixed, the after-loop (`repro_loop.py`, 300 runs)
failed twice at line 247 with `AssertionError: 110 != 100` —
**a second refund of 10 with only ONE refund row in the wallet**
(`logs/repro_loop_after.log`, iters 53 and 90). The two
instrumented loops (`repro_loop_instrumented.py`, 300 runs each)
caught it twice more with full forensics (iters 147 and 217 in
`logs/repro_loop_instr_a.log` / `repro_loop_instr_b.log`): coins
**110**, xp **24**, points **20**, one refund row. The trace
names the sequence exactly: attempt 1 credits the refund in the
settle transaction, `mark_applied` raises the watchdog
generation error (the transaction was reaped), the guard unwinds,
attempt 2 re-credits and commits — and the card already shows
🪙 110 and +12 XP 24/60. The extra +10 has no wallet row and the
xp/points are exactly double the baseline (12/10), so the second
payment came from an **absolute profile write, not a second
credit** — and the outcome/XP were applied twice.

The mechanism, proven deterministically by `repro_double_pay_c6.py`
(C6, below): a `record_outcome` / `add_xp` write that fails
inside an aborted settle attempt is deferred to a background
replay thread (`PlayerStore._retry_write_later` retries
immediately — the first attempt runs at once), and the replay
lands in the window between the abort and the retry:

- `record_outcome`'s `get` reads the transaction's uncommitted
  state, so the profile it builds already includes attempt 1's
  (rolled-back) wager credit (coins 100). When its `_write`
  fails, `_write` defers, capturing that snapshot. The replay's
  `_write_once(..., _retry=True)` persists it absolutely — with
  NO wallet row, because `record_outcome` journals nothing. The
  M-4 staleness guard does not drop it: the stored row is still
  the pre-attempt row (older than the snapshot), so it looks
  fresh — the guard only protects against a *later* settle, not
  against a replay landing between an abort and its retry. The
  rolled-back credit's coins are back (100) with no refund row.
- `add_xp`'s replay is a relative SQL increment (`xp = xp + 12`),
  so it adds +12 on top of whatever the retry awards inline.
- Attempt 2 (the retry) then re-credits the refund on top of the
  resurrected 100 → **110**, re-applies the outcome (+10 points)
  → **20**, and re-awards the XP (+12) → **24**. One refund row,
  because only attempt 2's credit journaled one.

The root is the same as C1–C3, one level deeper: the deferred
writes **escape the transaction that was supposed to contain
them**. The settle's atomicity covers only the writes that run
inside the transaction; a write deferred to a background thread
is outside it by construction, so an aborted attempt's deferred
writes survive the rollback and double-apply against the retry.
The fix is the same principle, extended to the settle's other
writes: inside the atomic settle they are exactly-once-or-loud
(see "What changed"). A related trap found while fixing it: the
XP block's `except` at `engine.py:3648` swallows the `award_xp`
raise, so a failed XP award would have let the attempt commit
with the XP silently lost — the loud XP failure is re-raised out
of that handler (see the engine row).

Two rig subtleties worth recording: `get` heals a SINGLE failed
read by itself (create + re-read succeeds), so the C2 rig must
fail the read persistently across the re-read; and delaying the
replay by sleeping inside the replay function holds the store
lock and wedges the settle itself (the first draft of the C2 rig
reaped the settle transaction that way) — the delay belongs
before the lock is taken.

Classes (a)/(c)/(d) are excluded the slice-186 way: the test's
expectations are the exact arithmetic of the escrow and the purse
(proven by the baseline probe: coins 100, xp 12, points 10,
games_played 1, single refund row); every rig reproduces in total
isolation with no predecessor (fresh engine + DB per run); the bet
and the quit are deterministic, so there is no unseeded outcome
being asserted. The night-mode money gap from slice 189's
leftovers (`night_settled`/`night_payout` outside the snapshot)
is NOT this test's mechanism — this test is a DM table, never a
night table, and the night shape needs no change here: the fix
below makes any wager credit loud, night included, but the
snapshot/unwind already covers the night guard's reason and the
night money gap stays a separate leftover.

### Stochastic reproduction

- **In-process loop ×300, before any fix**
  (`repro_loop.py`, `logs/repro_loop_before.log`): **0 failures /
  300 (0.00%)**, and the watchdog never fired in that run — the
  flake needs a >0.5s held writer inside the credit, a loaded-box
  event, not a per-run coin flip — so the loop is not the
  reproduction here; the deterministic rigs above are. The loop
  is still the honest stochastic record: the flake did not show
  in 300 quiet runs.
- **In-process loop ×300, after the C1–C3 fix only**
  (`logs/repro_loop_after.log`): **2 failures / 300 (0.67%)** —
  iters 53 and 90, both `AssertionError: 110 != 100`. This is the
  loop doing its job: it caught the double-pay (C6) that the
  loss-fix exposed, and the fix below was built from those two
  failures. The loop is not the reproduction for C6 either — the
  deterministic C6 rigs are — but it is the evidence that the
  double-pay is a live, loaded-box failure, not a rig artifact.
- **Instrumented loops ×300, after the full fix**
  (`repro_loop_instrumented.py`, `logs/repro_loop_instr_a2.log`,
  `logs/repro_loop_instr_b2.log`, two parallel runs under load):
  **0 failures / 300 (0.00%)** each — the 110 is gone. (The
  instrumented loops before the C6 fix had each failed once at
  110, 1/300 each — the forensics quoted above.)

## What changed

| File | Change |
|---|---|
| `nomorals/games/players.py` | `PlayerStore.add_coins` and `PlayerStore._write` gain a keyword-only `defer: bool = True` (default preserves behaviour for every other caller). With `defer=False` a failed profile read raises `StorageError` instead of deferring, and a `_write_once` that returns False raises instead of deferring — a no-defer credit either lands or is loud. `PlayerStore.record_outcome` and `PlayerStore.add_xp` gain the same keyword-only `defer` (C6): with `defer=False` a failed read/write raises instead of queueing a background replay — a deferred outcome replay would otherwise resurrect a rolled-back wager credit, and a deferred XP replay would double-award against the retry. (+93 / −6, incl. docstrings and the `StorageError` import) |
| `nomorals/games/purse.py` | `StorePurseBackend.credit` makes the wager credit with `defer=False` — exactly-once-or-loud: it lands in the caller's transaction or raises, never drifts to a background replay thread. `BoundPurse.credit` propagates a backend failure instead of swallowing it into 0: the old swallow let a transiently failed wager credit pass as paid. Callers that need soft behaviour already wrap this themselves (the starter-coins grant, the leave/resign paths); the settle path needs the failure loud. (+25 / −7) |
| `nomorals/games/progression.py` | `award_xp` gains a keyword-only `defer: bool = True` (C6): with `defer=False` a failed `add_xp` (or profile read) propagates instead of being swallowed by the never-raises contract — otherwise the settle could not abort on a failed XP award. Default `True` preserves "never raises" for every other caller. (+13 / −3) |
| `nomorals/games/engine.py` | `_finish_inner`'s `wager_settle` handler re-raises when the atomic settle is in force (`settle_cm is not None`), so a failed wager credit takes the transaction's abort path (rollback, guard unwind per slice 188, retry) and re-pays exactly once — instead of substituting "wager held" and committing with the escrow silently kept. Without a transaction in force there is no abort to take, so the legacy fallback still closes the table. The settle's `record_outcome` and `award_xp` calls pass `defer=(settle_cm is None)` (C6): loud inside the atomic settle, deferring as before when there is no transaction (a db-less settle has no abort path, so the replay stays its only recovery). The XP block's `except` re-raises the no-defer XP `StorageError` instead of swallowing it — without that, a failed award would let the attempt commit with the XP silently lost. (+54 / −2, incl. the `StorageError` import) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265, test files 2,556, total files 5,863 unchanged; total lines 2,261,980 → **2,262,083** (+103 counted),
`nomorals/` lines 1,471,966 → **1,472,069** (+103); date/branch → 2026-12-19 `feat/games-classes-improve-slice190`. |

No test changed, no production behaviour changed on the
no-abort path: a credit that lands returns exactly what it always
did, the guard still short-circuits a second settle, and a
`wager_settle` that succeeds never reaches the new raise. The
exactly-once claim now rests on the whole settle, not just the
credit — and the first version of this slice got it wrong: it
claimed no double-pay was possible from the credit fix alone,
and the after-loop disproved it within hours (2 failures at 110).
The hole was the settle's *other* writes deferring out of the
transaction. The corrected invariant, proven by the C6 rigs
below: **inside the atomic settle, no write is ever deferred** —
the credit, the outcome, and the XP award all either land or
raise, so an abort+retry is the ONLY recovery, and the retry
re-applies everything exactly once (proven by the single refund
row and the baseline xp/points in every after-rig below). No
new test was added: the deterministic rigs are the regression
proof, and they fail on pristine base and pass with the fix (a
rigged-outcome test asserting 100 would pass on base as well — it
could not satisfy the "must FAIL on base" rule for new tests).
The loud writes are themselves the guard: any future settle change
that swallows or defers a settle write fails this test.

Scope kept: the two other wager flakes
(`test_nonwager_loss_settle_is_byte_identical`,
`test_poker_buyin_and_quit_cashout`) and every other test/file
untouched. The fix does also close the same hole in the sibling
wager games (blackjack/slots/poker/craps credits go through the
same purse and the same settle handler) — that is the shared
mechanism, not scope creep — but their flakes keep their own
diagnosis and proof in their own slices.

## Before / after

Every "after" result below was re-run on the final code (the
C1–C3 fix plus the C6 fix) and recorded in the `*_after2.log`
files; the table cites the original after-logs where they are
the same result, and the after2 logs where the re-run matters
(file, neighbours, stale-guard, loops). No after-result below
comes from the C1–C3-only code.

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 (`target_alone_before.xml`) | pass, exit 0 |
| alone, pytest ×20 (plain) | **20 / 20 pass, 0 failures** (`target_x20_before_*.xml`) | **20 / 20 pass, 0 failures** (`target_x20_after2_*.xml`, re-run on the final code; the earlier run was also 20 / 20 in `target_x20_after_*.xml`) |
| alone, in-process loop ×300 | **0 failures / 300 (0.00%)** — the watchdog never fired in the quiet run, so the loop is not the reproduction (`logs/repro_loop_before.log`) | **0 failures / 300 (0.00%)** ×2 instrumented loops in parallel under load (`logs/repro_loop_instr_a2.log`, `logs/repro_loop_instr_b2.log`). On the way there, the loop after the C1–C3 fix only failed **2 / 300 (0.67%)** at `110 != 100` (`logs/repro_loop_after.log`) — that is what found C6; the instrumented loops before the C6 fix had each failed once at 110 too (`logs/repro_loop_instr_a.log`, `logs/repro_loop_instr_b.log`). |
| deterministic watchdog-reap rig, roulette (path b) | **passes** — slice 188's unwind covers it; `mark_applied` calls 2 (`logs/repro_roulette_before.log`) | **passes** — `mark_applied` calls 2 (`logs/repro_roulette_after.log`) |
| deterministic in-txn abort rig, roulette (path a) | **passes** — `record_outcome` calls 2, coins **100**, single refund row (`logs/repro_path_a_before.log`) | **passes** — `record_outcome` calls 2, coins **100**, xp 12, points 10, single refund row (`logs/repro_path_a_after.log`) |
| deterministic swallowed-credit rig (C1) | **FAILS** — `tests/test_wager_integrity.py:247`: `AssertionError: 90 != 100`, refund row absent (`logs/repro_swallowed_credit_before.log`) | **passes** — coins **100**, single refund row, xp 12, points 10 (`logs/repro_swallowed_credit_after.log`) |
| deterministic deferred-read rig (C2) | **FAILS** — `tests/test_wager_integrity.py:247`: `AssertionError: 90 != 100`, refund row absent at assertion, **100** 2s later when the replay lands (`logs/repro_defer_read_before.log`) | **passes** — coins **100**, single refund row (`logs/repro_defer_read_after.log`) |
| deterministic deferred-write rig (C3) | **FAILS** — `tests/test_wager_integrity.py:247`: `AssertionError: 90 != 100`, refund row absent, still **90** 2s later (replay dropped as stale) (`logs/repro_defer_write_before.log`) | **passes** — coins **100**, single refund row (`logs/repro_defer_write_after.log`) |
| deterministic double-pay rig, coins (C6) | **FAILS** — `tests/test_wager_integrity.py:247`: `AssertionError: 110 != 100`, coins **110**, xp 12, points **20**, single refund row (`logs/repro_double_pay_c6coins_before.log`). Forces attempt 1's outcome write to fail (deferred) + the reap at `mark_applied`, then runs the captured replay in the abort→retry window: the replay resurrects the rolled-back credit's coins with no wallet row, and the retry re-credits on top. | **passes** — coins **100**, xp 12, points 10, single refund row (`logs/repro_double_pay_c6coins_after.log`). Attempt 1 aborts at the loud outcome write (nothing deferred), attempt 2 is reaped, attempt 3 lands cleanly. |
| deterministic double-pay rig, XP (C6) | **FAILS on its own assertion** — the test passes at coins **100** but xp is **24** (rig exits 1; `logs/repro_double_pay_c6xp_before.log`). Forces attempt 1's XP award to fail (deferred) + the reap, then runs the captured replay in the abort→retry window: the relative +12 replay plus the retry's own +12. | **passes** — coins **100**, xp **12**, points 10, single refund row (`logs/repro_double_pay_c6xp_after.log`). Attempt 1 aborts at the loud XP award (re-raised out of the XP block), attempt 2 is reaped, attempt 3 lands cleanly. |
| combined double-pay rig (C6, all three failures) | **FAILS** — `AssertionError: 110 != 100`, coins **110**, xp **24**, points **20**, single refund row (`logs/repro_double_pay_c6_before.log`). Forces the outcome failure + the XP failure + the reap in one attempt, with the replays run in the abort→retry window. | — (not re-run after the fix: the loud failures each correctly consume one of the three settle attempts, so three forced failures leave no clean attempt — the test ends at 90, correctly aborted, not double-paid. The split rigs above are the after-proof for each half.) |
| baseline profile (no abort) | coins 100, xp 12, points 10, games_played 1, single refund row (from the path-a before-run and the plain before-run) | identical — coins **100**, xp 12, points 10, games_played 1, single refund row (`logs/baseline_after.log`) |
| deterministic watchdog-reap rig (personal wallet, slice 188's) | — (slice 188's after-run passed on this base; re-run here to prove this slice's guard-path change does not regress it) | **passes** — final coins **1080**, payout row present, `mark_applied` calls 2 (`logs/repro_slots_personal_after.log`) |
| deterministic watchdog-reap rig (group, slice 189's) | — (slice 189's after-run passed on this base; re-run here for the same reason) | **passes** — estate **1200**, single `(400, 'game:slots slots payout')` entry, `mark_applied` calls 2 (`logs/repro_slots_group_after.log`) |
| reason-preservation rig (slice 189's, all shapes) | — (re-run here: this slice touches the same guard path) | **ALL PASS** (`logs/repro_reasons_after.log`) |

### The file — `tests/test_wager_integrity.py` (25 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | — (not run before; slice 189's after-run was 25 / 0 / 0 on this base — the valid baseline, since slice 189 changed only production code and census docs) | **25 / 0 / 0** (`file_plain_after2.xml`, re-run on the final code after the C6 fix; the earlier C1–C3 run was also 25 / 0 / 0 in `file_plain_after.xml`) |
| isolated (`NM_HOME` set) | — (same baseline) | **25 / 0 / 0** (`file_iso_after2.xml`, re-run on the final code; the earlier run was also 25 / 0 / 0 in `file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 189 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_plain_after2_1/2/3.xml`, re-run on the final code after the C6 fix; the earlier C1–C3 runs were also 248 / 0 / 1 ×3 in `neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_iso_after2_1/2/3.xml`, re-run on the final code; the earlier runs were also 248 / 0 / 1 ×3 in `neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | `test_9_boomplay_search_live` (same skip in every run) |

The plain after2 runs rewrote the same four real-home paths
(their mtimes advanced from the after1 values); the isolated
runs use a scratch `NM_HOME` and touch nothing real; the
planning journal stays ABSENT.

### Ruff on the touched files

Base counts via `git show 8d46de31:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical finding set (same codes, messages) |
| `nomorals/games/players.py` | 11 | 11 — identical finding set |
| `nomorals/games/purse.py` | 0 | 0 — identical |
| `nomorals/games/progression.py` | 0 | 0 — identical |

All findings are pre-existing and untouched. (Counts are total
findings in `--output-format=concise`, locations stripped; the
unique (code, message) sets are identical too — engine 11→11,
players 6→6, purse 0→0, progression 0→0.)

### Census — counts moved, docs updated

The edit adds counted code lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen2.txt`) moves
the totals: test functions **53,265**, test files 2,556, total
files 5,863, total lines **2,261,980 → 2,262,083** (+103),
`nomorals/` lines **1,471,966 → 1,472,069** (+103). (The first
regen of this slice, after the C1–C3 fix only, gave 2,262,035 /
1,472,021 — +55; the C6 fix adds a further +48.) README updated
in its 3 spots and `docs/SUITE_RUNTIME.md` in its measured-shape
block, date/branch → 2026-12-19
`feat/games-classes-improve-slice190`, in the same commit; no .py
file was added or removed between the regen and the commit.
`tests/test_stale_numbers.py` passes **7/7** after (run together
with the slice-169 guard test, `tests/test_lazy_constants_guard.py`
4/4 — 11/11 in `stale_guard_after2.xml`; the earlier run was also
11/11 in `stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s190/nmhome-doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s190/tmp` — one attempt,
**exit 0**, 14:48:50 → 14:57:00 UTC (**490s**; the expected
225–435s window was exceeded because the box was loaded with the
neighbour and loop runs at the same time), **14 ✓ / 8 ✗**
(`logs/doctor.log`, `logs/doctor.time`). No tracebacks. The 8 ✗
are the usual informational notes (no LLM provider → scripted
mock; native libs libvecsim/libmlptrain/libbpe/libmemextract not
built → pure-Python fallbacks; frida/gdb not provisioned on this
machine). Doctor is a health report, NOT a boot — never claim
"Devon: ready" from it.

## Leftovers

- **The wager flakes** (`test_nonwager_loss_settle_is_byte_identical`,
  `test_poker_buyin_and_quit_cashout`) — untouched, each needs its
  own investigation. Note for those slices: the credit is now loud
  and the settle aborts on a wager failure, so a timeout-shaped
  flake in those tests would already take the retry path — their
  diagnosis should start from the rigs here (C1/C2/C3/C6) and prove
  which shape, if any, still bites.
- **Roulette night-mode settle-abort money gap (pre-existing,
  slice 189 leftover, still open):** `night_settled` /
  `night_payout` are NOT covered by slice 188's guard
  snapshot/unwind, so a transactional-purse night settle aborted
  mid-flight still loses the credit on retry. This slice did not
  need it: the target test is a DM table, and the night guard's
  reason is already preserved (slice 189). What this slice adds
  for the night path is that a night credit that fails outright
  now raises instead of vanishing — the money-half gap (a
  successful night credit lost when the settle aborts) still
  belongs to a later slice, which should extend the snapshot to
  the night shape the slice-188 way.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–189.
- **Observation, not a failure:** the loop logs show watchdog
  "rolling back transaction" lines with logged `game finish
  failed: roulette` tracebacks — the engine's designed
  settle-abort path under rapid in-process iteration, recovered
  by the retry; recorded here so a future reader of the log is
  not surprised. The live trigger for the >0.5s held writer
  inside a wager credit is still unidentified — the most likely
  holders are a scheduler job's transaction or another chat's
  settle landing behind the credit's write on a loaded box. The
  fix does not depend on the trigger: ANY settle write that does
  not land now aborts the attempt and re-applies exactly once.
  Note the correction this slice had to make to itself: the first
  version claimed no double-pay was possible from the credit fix
  alone, and the after-loop disproved it (2 failures at 110) —
  the deferred outcome/XP replays were the hole, and they are
  closed by the C6 change, not by the credit change.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–189's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
