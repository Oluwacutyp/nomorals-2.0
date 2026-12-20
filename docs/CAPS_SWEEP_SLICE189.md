# Caps sweep — slice 189: the remaining group slots flake `test_group_open_table_forced_win_pays_the_estate` — a settle-abort retry that drops the reason

## What this slice did

The remaining named group slots flake, settled with evidence and
fixed at the cause: when the stale-transaction watchdog reaps a
group slots settle mid-finish, the engine's retry **prints the
wrong reason**. The diagnosis is **class (b): a production bug**
— the settle-abort retry path drops the wager reason while the
money stays exactly right. The deterministic probe below forces
the watchdog to reap the settle and runs the test method
unmodified: before the fix it fails with `AssertionError: 'Ada:
+200 🪙 (slots paid 2x on 200)' not found in ... 'Ada: +200 🪙
(slots wager)' ...` at line 283 while the estate sits at exactly
**1200** with a single `(400, 'game:slots slots payout')` entry —
and the quiet in-process loop caught it live too, **1 failure /
300 (0.33%)** at iter 15, the same line-283 assertion. The fix is
production-side, in every `wager_settle` implementation and the
engine's guard snapshot: the reason now rides with the guard
(`wager_why` alongside `wager_net`, `night_why` for roulette
night, a per-player `wager_why` dict for poker/craps), so a
retried settle re-issues the original reason instead of the
generic `"<game> wager"`. No test changed, no assertion weakened,
no test skipped or deleted, no new test added. Classification:
**production defect in the settle-retry path, fixed at the cause**
— the spin, the forced reels, the bet and the settle computation
are all correct; the retry's early return remembered the net and
dropped the reason.

Worktree `~/workspace/nomorals-2.0-gc-s189`, base `1d0d1784`
(slice 188 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s189/tmp`. All probes, loops,
scripts and logs live under `~/workspace/cap-sweep-scratch/s189/`
(`repro_group.py`, `repro_personal.py`, `repro_loop_group.py`,
`repro_reasons.py`, `baseline_profile_group.py`, `after_neigh.sh`,
`after_neigh_resume.sh`, `runs/`, `logs/`).

## Diagnosis — the retry remembers the net and drops the reason

### The flake, as observed

`test_group_open_table_forced_win_pays_the_estate`
(`tests/test_slots_quickstart.py:279-284`) opens a group slots
table, forces cherry reels via `force_reels`, bets 200
(`/slots 200`: cherries pay 2x) and asserts the reply carries
`"Ada: +200 🪙 (slots paid 2x on 200)"` and the estate balance is
exactly **1200** (1000 seed − 200 bet + 400 payout). The forced
reels are deterministic, the bet is exact, and the settle math is
exact — so the flake is not in the reels, the wager, or the
payout. It is in the finish: the settle transaction is reaped
mid-flight and the retry prints wrong.

### The two durabilities, and why only the reason breaks

Slice 188 proved the mechanism. `SlotsGame.wager_settle`
(`casino.py`) sets `s["wager_settled"] = True` and
`s["wager_net"] = net` the moment it credits the purse, and the
engine's finish returns `(net, why)` where `why` is computed
fresh each call — `"slots paid 2x on 200"` on the first call, but
the early return on a second call was a hardcoded
`"slots wager"`. The two purses behave differently on a rollback:

- **Games wallet (DM purse):** the credit rolls back with the
  transaction, so slice 188 unwinds the guard and the retry
  re-credits and recomputes the reason fresh — the personal
  test is whole again.
- **Group estate (JSON ledger):** the credit journals outside
  the transaction, so it SURVIVES the rollback — and the guard
  must stay put, or the retry would double-pay (slice 188's
  group safety probe: estate exactly 1200, one payout entry).
  The retry therefore takes the early return, which re-issues
  the net (+200) with the generic reason. The money is right;
  the message is wrong.

So the fix is not in the unwind — the unwind must NOT fire for
the estate — but in the early return itself: carry the reason
with the guard, so the short-circuit that correctly protects
the money also preserves the words.

### The deterministic repros

`repro_group.py` (adapted from slice 188's `repro_group.py`,
same forced watchdog reap: on the first
`SettlementStore.mark_applied` call it queues a waiter write
from a second thread and sleeps 7s, past the 1.0s
waiter-tightened idle bound) runs the test method unmodified.

Before the fix, the watchdog repro fails deterministically:

```
write agents: rolling back transaction held by thread MainThread
  for 5.9s — idle for 5.8s with no statement in flight (writer idle)
game finish failed: slots
  File ".../engine.py", line 2846, in _finish
    msgs, rematch_mem, fair_mem = self._finish_inner(...)
  File ".../engine.py", line 3679, in _finish_inner
    settle_store.mark_applied(room.id, settle_receipts)
  ...
  StorageError: transaction was rolled back by the
  stale-transaction watchdog; the transaction was lost
PROBE-G: mark_applied calls=2 estate balance=1200 (expected 1200)
PROBE-G: wager entries=[(1000, 'seed funding'),
  (-200, 'game:slots slots bet'), (400, 'game:slots slots payout')]
tests/test_slots_quickstart.py:283:
  AssertionError: 'Ada: +200 🪙 (slots paid 2x on 200)' not found in
  '... Ada: +200 🪙 (slots wager) ... 🪙 𝟙𝟚𝟘𝟘 ...'
```

The reply line and the estate disagree in exactly the way the
mechanism predicts: the message re-issues the net from the
early-return (generic "slots wager" reason), while the estate
holds exactly one 400 payout — the money is correct, the reason
is lost.

Classes (a)/(c)/(d) are excluded the slice-186 way: the test's
expectations are the exact arithmetic of the paytable and the
estate (proven by the baseline probe: estate 1200, Ada personal
80 coins / 30 XP / 1050 points, games_played 1); the flake
reproduces in total isolation with no predecessor (the
deterministic rig and the loop below run the method alone in a
fresh engine + DB + estate); the forced reels are deterministic,
so there is no unseeded outcome being asserted.

### Stochastic reproduction

- **In-process loop ×300, before the fix**
  (`repro_loop_group.py`, `logs/repro_loop_group_before.log`):
  **1 failure / 300 (0.33%)**, iter 15, the line-283 assertion
  with the same `'Ada: +200 🪙 (slots wager)'` reply. The log
  shows 4 watchdog "rolling back transaction" lines and 1
  "game finish failed" — the reap fired once in the quiet run
  and the retry produced the wrong reason. Unlike slice 188's
  0/300, this loop caught the flake live; it is the honest
  stochastic record for the group path.
- **Slice 107's log is NOT this flake:** `s107/base_both.log`
  shows this test failing, but on the pre-re-pin wording — fixed
  in slice 107, a different cause.

## What changed

| File | Change |
|---|---|
| `nomorals/games/games/casino.py` | Every `wager_settle` carries `wager_why` alongside `wager_net`: the early return re-issues the stored reason (`s.get("wager_why") or "<game> wager"` — the fallback keeps the old output for rooms settled before this landed, which have no `wager_why`); every guard-setting site stores the matching reason (win / push / loss / refund / no-wager, and the leave refund `"… bet refunded"`); the guard triple is now set together after the reason is computed. Roulette night mode gets the same treatment per player (`night_why` dict, early return re-issues it, fallback `"roulette night wager"`). (+41 / −16) |
| `nomorals/games/games/wild.py` | Poker/craps: the per-player reason rides with the per-player guard. `_cash_out` — the one place both `wager_settle` and `wager_leave` cash out through — now computes and stores `wager_why[player.key]` alongside `wager_settled[player.key]`; both `wager_settle` early returns read the dict with the generic fallback. The why computation moved, not duplicated: `wager_settle` returns the stored reason, and the now-unused `cash` binding is `_cash`. (+30 / −18) |
| `nomorals/games/engine.py` | `_snapshot_wager_guard` snapshots `wager_why` too (dict shape copied, never aliased, like the other guard keys); `_unwind_aborted_wager_settle` pops `wager_why` before restoring the snapshot, so an aborted attempt's reason cannot outlive its net and a pre-finish guard (e.g. from a leave) keeps the reason it settled with. (+13 / −5, incl. docstrings) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265, test files 2,556, total files 5,863 unchanged; total lines 2,261,946 → **2,261,980** (+34 counted), `nomorals/` lines 1,471,932 → **1,471,966** (+34); date/branch → 2026-12-19 `feat/games-classes-improve-slice189`. |

No test changed, no production behaviour changed on the
no-abort path: the first settle computes and returns the same
reason it always did (now also stored), the guard still
short-circuits the credit on a second call, and a direct
`_finish_inner` caller has no snapshot, so the unwind is a
no-op there. No double-pay is possible from this change: the
credit path is untouched — only the string the early return
hands back changed, and the estate rig below still shows a
single payout entry. No new test was added: the deterministic
rigs are the regression proof, and they fail on pristine base
and pass with the fix (a rigged-outcome test asserting the
reason would pass on base as well — it could not satisfy the
"must FAIL on base" rule for new tests). The stored reason is
itself the guard: any future settle change that drops a wager
reason on retry fails this test.

Scope kept: the three wager flakes and every other test/file
untouched. In particular the group forced-win test was not
touched — its assertions are correct and now pass under the
forced reap.

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 (`target_alone_before.xml`) | pass, exit 0 |
| alone, pytest ×20 (plain) | **20 / 20 pass, 0 failures** (`target_x20_before_*.xml`) | **20 / 20 pass, 0 failures** (`target_x20_after_*.xml`) |
| alone, in-process loop ×300 | **1 failure / 300 (0.33%)** — iter 15, line 283, `'Ada: +200 🪙 (slots wager)'` reply; 4 watchdog rollback lines, 1 "game finish failed" (`logs/repro_loop_group_before.log`) | **0 failures / 300 (0.00%)** (`logs/repro_loop_group_after.log`) — but the watchdog never fired in that run (0 rollback lines), so the loop is NOT the proof the flake is gone; the deterministic rigs below are |
| deterministic watchdog-reap rig (group path) | **FAILS** — `tests/test_slots_quickstart.py:283`: `AssertionError: 'Ada: +200 🪙 (slots paid 2x on 200)' not found in ... 'Ada: +200 🪙 (slots wager)' ...`, estate **1200**, single `(400, 'game:slots slots payout')` entry, `mark_applied` calls 2 | **passes** — estate **1200**, same single payout entry, `mark_applied` calls 2, reply carries `"slots paid 2x on 200"` (`logs/repro_group_after.log`, re-run on final code in `logs/repro_group_final.log`) |
| baseline profile (no abort) | estate 1200, entries `[(1000, 'seed funding'), (-200, 'game:slots slots bet'), (400, 'game:slots slots payout')]`, Ada personal coins 80, xp 30, points 1050, games_played 1 (`logs/baseline_group_before.log`) | identical — the retry awards XP/points exactly once, no double-apply (`logs/baseline_group_after.log`) |
| deterministic watchdog-reap rig (personal wallet, slice 188's) | — (slice 188's after-run passed on this base; the rig was re-run here to prove this slice's guard-path change does not regress it) | **passes** — final coins **1080**, payout row present, `mark_applied` calls 2 (`logs/repro_personal_after.log`) |
| reason-preservation rig (all shapes) | — (new probe for this slice; see below) | **ALL PASS** (`logs/repro_reasons_after.log`) |

### The reason-preservation rig (`repro_reasons.py`)

A second `wager_settle` call — the retry's early return — must
re-issue the FIRST call's exact reason string and move no money,
for every guard shape. All nine checks pass on the final code:

| Shape | First call | Second call |
|---|---|---|
| poker win | `(60, "poker cashed out 260 on a 200 buy-in")` | identical, balance 1060 unchanged |
| poker leave → settle | leave note `💰 Ada cashes out 180 chips…`, settle `(-20, "poker buy-in lost at the table")` | — (the leave cash-out's reason survives) |
| craps win | `(30, "craps cashed out 130 on a 100 buy-in")` | identical, balance 1030 unchanged |
| craps leave → settle | leave note `💰 Ada cashes out 80 chips…`, settle `(-20, "craps buy-in lost at the table")` | — |
| roulette night Ada | `("roulette night paid 20 on 10 staked")` | identical, balance 1020 unchanged |
| roulette night Bob | `("roulette night wager lost")` | identical, balance 1000 unchanged |
| slots win | `(200, "slots paid 2x on 200")` | identical, balance 1200 unchanged |
| slots refund | `(0, "slots bet refunded — table closed")` | identical, balance 1000 unchanged |
| blackjack push | `(0, "blackjack push — stake returned")` | identical, balance 1000 unchanged |

### The file — `tests/test_slots_quickstart.py` (17 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **17 / 0 / 0** (slice 188's after-run on this exact base) | **17 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **17 / 0 / 0** (slice 188's after-run on this exact base) | **17 / 0 / 0** (`file_iso_after.xml`) |

No before-phase in-file run was taken on this worktree (the
before evidence above is the loops + rigs + ×20): the before
column is slice 188's after-runs, taken on this exact base
(`1d0d1784` = slice 188 head) with the same file — the valid
baseline, since slice 188 changed only production code and the
census docs.

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 188 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |

The failure set is identical before and after: no failure in
any neighbour run. Note on the run itself: a runtime restart
killed the first neighbour script mid plain-run-2 (86%
complete, partial log, no XML); the resume script re-ran plain
2/3 and iso 1/2/3, and plain 1's completed XML was kept and
verified (248/0/1) rather than re-run. Both attempts are
reported honestly here; only completed runs are used as
evidence. Real-home churn on the plain runs is the same four
paths slices 181–188 recorded
(`failures/agency.json`, `failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` — plain
runs only; isolated runs change 0 paths, confirmed by mtimes);
the planning journal stays ABSENT throughout.

### Ruff on the touched files

Base counts via `git show 1d0d1784:<path>` piped to ruff with
`--stdin-filename`, vs the worktree files after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical finding set (same codes, line numbers shifted +10 by the insertions) |
| `nomorals/games/games/casino.py` | 3 | 3 — identical, including line numbers |
| `nomorals/games/games/wild.py` | 12 | 12 — identical finding set (same codes, line numbers shifted by the insertions) |

All findings are pre-existing and untouched. In particular no
new F841 appears for the `_cash` binding in the wild
`wager_settle` methods.

### Census — counts moved, docs updated

The edit adds counted code lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen.txt`,
re-run after the final edit in `logs/regen2.txt` — same
numbers) moves the totals: test functions **53,265**,
test files 2,556, total files 5,863, total lines **2,261,946 →
2,261,980** (+34), `nomorals/` lines **1,471,932 → 1,471,966**
(+34). README updated in its 3 spots and
`docs/SUITE_RUNTIME.md` in its measured-shape block, date/branch
→ 2026-12-19 `feat/games-classes-improve-slice189`, in the same
commit; no .py file was added or removed between the regen and
the commit. `tests/test_stale_numbers.py` passes **7/7** after
(run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`,
run from inside the worktree with `PYTHONPATH` pointed at the
worktree and `TMPDIR=~/workspace/cap-sweep-scratch/s189/tmp`.

- Single attempt (`logs/doctor.log`, `logs/doctor.time`): exit code
  **0**, captured directly, 14:17:17 → 14:21:22 UTC (245 s). No retry needed.
- Output: health report, no tracebacks.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–188. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s189/logs/doctor.log`.

## Leftovers

- **The wager flakes** (`test_nonwager_loss_settle_is_byte_identical`,
  `test_poker_buyin_and_quit_cashout`,
  `test_roulette_bet_escrows_and_quit_refunds`) — untouched, each
  needs its own investigation. Note for those slices: the
  `wager_why` / `night_why` stores added here are the reason
  half of the guard; any money-half fix to those paths should
  keep the reason stores in step.
- **Roulette night-mode settle-abort money gap (pre-existing,
  out of scope):** `night_settled` / `night_payout` are NOT
  covered by slice 188's guard snapshot/unwind, so a
  transactional-purse night settle aborted mid-flight still
  loses the credit on retry — the retry now prints the right
  reason (proven by the night rows in the reasons rig) but the
  money loss is the same class slice 188 fixed for the bool+net
  and per-player-dict shapes. Extending the snapshot to the
  night shape belongs to a later slice, not this one.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–188.
- **Observation, not a failure:** the after-loop's 0/300 is not
  proof the flake is gone — the watchdog never fired in that
  run, so no iteration took the retry path at all. The
  deterministic rigs (forced reap, before FAIL / after PASS) are
  the proof; the loop is only the honest stochastic record. The
  live trigger for the >1s idle gap inside a settle (with a
  waiter queued) is still unidentified — the most likely waiter
  is the engine scheduler thread's write landing behind the
  settle transaction on a loaded box. The fix does not depend on
  the trigger: ANY settle abort on the group path now re-issues
  the original reason.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–188's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
