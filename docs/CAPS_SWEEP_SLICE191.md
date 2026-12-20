# Caps sweep — slice 191: the poker buy-in/quit-cashout flake `test_poker_buyin_and_quit_cashout` — a second settle abort that re-uses a corrupted guard snapshot

## What this slice did

The remaining named poker flake, settled with evidence and
fixed at the cause. The first pass over slices 188–190's
failure classes found nothing wrong with the poker path: the
watchdog reap, the in-transaction abort, and the swallowed /
deferred / double-pay credit failures (C1/C2/C3/C6) all pass
on this base — slices 188–190's fixes already cover them. The
flake is a shape those slices never exercised: **two
consecutive settle aborts**. The diagnosis is **class (b): a
production bug** — an aliasing defect in slice 188's guard
unwind. The deterministic probes below force two aborts in one
finish (an in-transaction abort, then a watchdog reap) and run
the test method unmodified: before the fix all three fail with
`AssertionError: 300 != 500` at line 266 — the 200-coin
cash-out is lost outright, no cash-out row in the wallet. The
fix is production-side, one function in the engine: the unwind
now restores the guard snapshot with fresh copies of its dicts
instead of aliasing the snapshot's own dicts into room state,
so the next attempt's in-place guard mutation can no longer
corrupt the snapshot a second abort needs. No test changed, no
assertion weakened, no test skipped or deleted, no new test
added. Classification: **production defect in the
settle-retry path, fixed at the cause** — the buy-in, the
blinds, the mid-hand quit and the cash-out computation are all
correct; the guard restore was wrong.

Worktree `~/workspace/nomorals-2.0-gc-s191`, base `21d64bce`
(slice 190 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and
pytest run — see the editable-install trap note in slice 181).
`TMPDIR=~/workspace/cap-sweep-scratch/s191/tmp`. All probes,
loops, scripts and logs live under
`~/workspace/cap-sweep-scratch/s191/`
(`baseline_poker.py`, `repro_poker_reap.py`,
`repro_poker_path_a.py`, `repro_poker_c1.py`,
`repro_poker_c2.py`, `repro_poker_c3.py`,
`repro_poker_c6coins.py`, `repro_poker_c6xp.py`,
`repro_poker_c6.py`, `repro_poker_c6coins_instr.py`,
`repro_poker_loop.py`, `s190_repro_*.py` (the slice-190
regression rigs re-pointed at this worktree),
`after_neigh.sh`, `after_target_file.sh`, `pristine/` (a
`git archive` of the base commit, for the before-loop only),
`runs/`, `logs/`).

## Diagnosis — the second abort restores a guard the first abort's retry already rewrote

### The flake, as observed

`test_poker_buyin_and_quit_cashout`
(`tests/test_wager_integrity.py:259-266`) seeds 500 coins,
opens a DM poker table (200 buy-in escrowed, coins 300),
quits mid-hand — stack 196 + the 4 big-blind committed = 200 —
and asserts the coins are exactly **500**. The buy-in, the
blinds and the cash-out arithmetic are exact, and the cash-out
is a single credit of 200 with net 0, so a failure that keeps
the buy-in leg but loses the cash-out fails only the last
assertion, at line 266.

### What slices 188–190 already covered — and what they did not

Every single-abort rig from slices 188–190 was re-run first,
adapted to the poker path, and every one passes on this base:

- **Reap at `mark_applied` (path b)** (`repro_poker_reap.py`):
  the watchdog is forced to reap the settle transaction at the
  flip; the retry re-credits and the test **passes** (coins 500,
  single cash-out row, `mark_applied` calls 2).
- **In-transaction abort at `record_outcome` (path a)**
  (`repro_poker_path_a.py`): the raise inside the transaction
  try rolls the settle back; the retry re-credits, coins **500**
  (`record_outcome` calls 2).
- **C1 — swallowed credit** (`repro_poker_c1.py`):
  `add_coins` raises once for the `"game:poker poker
  cash-out"` credit; slice 190's loud credit aborts and the
  retry re-pays, coins **500**.
- **C2 — deferred read** (`repro_poker_c2.py`): the
  `game_players` read fails persistently inside
  `wager_settle`; the credit is loud, the retry re-pays, coins
  **500** (read-failures fired 2).
- **C3 — deferred write** (`repro_poker_c3.py`): the cash-out
  upsert returns False once; the credit is loud, the retry
  re-pays, coins **500**.
- **Baseline** (`baseline_poker.py`): coins **500**, xp **18**,
  points **20**, games_played 1, single `(200, 'game:poker
  poker cash-out')` row.

The hole needs **two** aborts in one finish — the shape a
loaded box produces (a 0.5s write-bound timeout abort, then a
watchdog reap on the retry) and the shape no earlier rig
exercised, because every earlier rig aborts at most once
before a clean attempt commits.

### The double-abort failure (C6 adapted to poker)

The C6 rigs force attempt 1 to abort inside the transaction
(the outcome write fails, loud since slice 190) and attempt 2
to be reaped at `mark_applied`, then run the test unmodified.
Before the fix all three fail at line 266 with
`AssertionError: 300 != 500` — **a loss, not roulette's
double-pay**: the cash-out row is absent entirely, xp 18,
points 20 (the progression landed; only the money is gone).
The instrumented rig (`repro_poker_c6coins_instr.py`,
`logs/repro_poker_c6coins_instr_before.log`) names the
sequence exactly:

```
snapshot: {'wager_settled': {}}
attempt #1: _cash_out credits 200, guard={'telegram:111': 0}
  outcome write fails -> abort, unwind restores guard={}
attempt #2: _cash_out credits 200 again, guard={'telegram:111': 0}
  mark_applied raises (reap) -> unwind:
    snapshot={'wager_settled': {'telegram:111': 0}}   <- CORRUPTED
    guard-after={'telegram:111': 0}                    <- NOT unwound
attempt #3: wager_settle -> (0, 'poker wager')  (early return, no credit)
  commits at coins 300, no cash-out row
```

The mechanism: `_snapshot_wager_guard` (slice 188) copies the
per-player dict when it snapshots (`dict(val)`), so the
snapshot starts independent — but `_unwind_aborted_wager_settle`
restored it with `room.state.update(snap)`, which installs the
snapshot's OWN dict objects into `room.state`. The next
attempt's `_cash_out` mutates that dict in place
(`s.setdefault("wager_settled", {})[player.key] = net`), so the
snapshot itself now reads `{'telegram:111': 0}`. The second
abort's unwind then "restores" the aborted attempt's own guard,
and the retry's `wager_settle` early-returns with the generic
reason and never re-credits. The combined C6 rig shows the
same corruption in its limit form: attempts #1 and #2 abort
loud, attempt #3 is reaped, the 3-attempt budget is exhausted
and the test ends at 300 with xp 0 / points 0 — correctly
aborted, nothing double-paid (the slice-190 caveat shape; see
below).

Only the per-player dict shape bites: the casino bool+net
shape has no in-place mutation, so `room.state.update(snap)`
is harmless there — which is why slices 188–190's single-abort
rigs all passed and the double-abort shape was never
exercised. Craps shares the dict shape (`wild.py`
`_cash_out`, same `setdefault` mutation), so the same
double-abort would lose a craps cash-out too; the fix is in
the shared unwind, so it covers both — but the craps test is
not named flaky and keeps its own diagnosis if it ever is.

Classes (a)/(c)/(d) are excluded the slice-186 way: the
test's expectations are the exact arithmetic of the buy-in,
the blinds and the purse (proven by the baseline probe: coins
500, xp 18, points 20, games_played 1, single cash-out row);
every rig reproduces in total isolation with no predecessor
(fresh engine + DB per run); the buy-in and the quit are
deterministic, so there is no unseeded outcome being asserted.

### Stochastic reproduction

- **In-process loop ×300, before the fix**
  (`repro_poker_loop.py`, `logs/repro_poker_loop_before.log`,
  run against a pristine `git archive` of the base commit):
  **0 failures / 300 (0.00%)** — the flake needs two
  consecutive settle aborts in one finish, a loaded-box event,
  not a per-run coin flip — so the loop is not the
  reproduction here; the deterministic rigs above are. The
  loop is still the honest stochastic record: the flake did
  not show in 300 quiet runs.
- **In-process loop ×300, after the fix**
  (`logs/repro_poker_loop_after_retry.log`): **0 failures /
  300 (0.00%)**. The first after-loop attempt was killed
  mid-run by a runtime restart (no final line in
  `logs/repro_poker_loop_after.log` — partial, discarded);
  the retry completed cleanly. Both attempts are reported
  honestly here; only the completed run is used as evidence.

## What changed

| File | Change |
|---|---|
| `nomorals/games/engine.py` | `_unwind_aborted_wager_settle` restores the guard snapshot with fresh copies of its dict values (`room.state[key] = dict(val) if isinstance(val, dict) else val`) instead of `room.state.update(snap)`. The snapshot's dicts are never aliased into room state again, so a retry attempt's in-place guard mutation (`_cash_out`'s `setdefault(...)[key] = net`) cannot corrupt the snapshot a later abort needs — a second abort now unwinds to the true pre-finish guard and the retry re-credits exactly once. The docstring names the aliasing rule. (+14 / −2, incl. the docstring) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,265, test files 2,556, total files 5,863 unchanged; total lines 2,262,083 → **2,262,095** (+12 counted), `nomorals/` lines 1,472,069 → **1,472,081** (+12); date/branch → 2026-12-19 `feat/games-classes-improve-slice191`. |

No test changed, no production behaviour changed on the
no-abort path or on a single abort: the snapshot is taken the
same way, the first unwind restores the same values (now as
fresh copies — the values are identical, only the aliasing is
gone), the guard still short-circuits a second settle, and a
direct `_finish_inner` caller has no snapshot, so the helper
is a no-op there. No double-pay is possible from this change:
the unwind still only fires after a settle abort, and only for
purses whose credits join the rolled-back transaction; the
credit path is untouched. No new test was added: the
deterministic rigs are the regression proof, and they fail on
pristine base and pass with the fix (a rigged-outcome test
asserting 500 would pass on base as well — it could not
satisfy the "must FAIL on base" rule for new tests). The
double-abort rigs are themselves the guard: any future settle
change that aliases the snapshot into state fails this test.

Scope kept: the last wager flake
(`test_nonwager_loss_settle_is_byte_identical`) and every
other test/file untouched. The fix does also close the same
hole for craps (same dict shape, same shared unwind) — that
is the shared mechanism, not scope creep — but the craps test
keeps its own diagnosis if it ever flakes.

## Before / after

### The target test

| | before (pristine base) | after |
|---|---|---|
| alone, pytest (plain) | pass, exit 0 | pass, exit 0 |
| alone, pytest ×20 (plain) | **20 / 20 pass, 0 failures** (`target_x20_before_*.xml`) | **20 / 20 pass, 0 failures** (`target_x20_after_*.xml`) |
| alone, in-process loop ×300 | **0 failures / 300 (0.00%)** — against a pristine `git archive` of the base commit (`logs/repro_poker_loop_before.log`) | **0 failures / 300 (0.00%)** (`logs/repro_poker_loop_after_retry.log`; the first after attempt was killed mid-run by a runtime restart — partial log, discarded, retry completed) |
| deterministic watchdog-reap rig, poker (path b) | **passes** — slice 188's unwind covers a single abort; coins **500**, single cash-out row, `mark_applied` calls 2 (`logs/repro_poker_reap_before.log`) | **passes** — coins **500**, single cash-out row (`logs/repro_poker_reap_after.log`) |
| deterministic in-txn abort rig, poker (path a) | **passes** — `record_outcome` calls 2, coins **500**, xp 18, points 20 (`logs/repro_poker_path_a_before.log`) | **passes** — same numbers (`logs/repro_poker_path_a_after.log`) |
| deterministic swallowed-credit rig (C1) | **passes** — slice 190's loud credit covers it; coins **500** (`logs/repro_poker_c1_before.log`) | **passes** — coins **500** (`logs/repro_poker_c1_after.log`) |
| deterministic deferred-read rig (C2) | **passes** — coins **500**, read-failures fired 2 (`logs/repro_poker_c2_before.log`) | **passes** — coins **500** (`logs/repro_poker_c2_after.log`) |
| deterministic deferred-write rig (C3) | **passes** — coins **500**, write-failures fired 1 (`logs/repro_poker_c3_before.log`) | **passes** — coins **500** (`logs/repro_poker_c3_after.log`) |
| deterministic double-abort rig, coins (C6) | **FAILS** — `tests/test_wager_integrity.py:266`: `AssertionError: 300 != 500`, coins **300**, no cash-out row, attempt #3 early-returns `(0, 'poker wager')` (`logs/repro_poker_c6coins_before.log`; forensics in `logs/repro_poker_c6coins_instr_before.log`) | **passes** — coins **500**, xp 18, points 20, single cash-out row, `mark_applied` calls 2 (`logs/repro_poker_c6coins_after.log`). Attempt #1 aborts at the loud outcome write, attempt #2 is reaped, attempt #3 lands cleanly. |
| deterministic double-abort rig, XP (C6) | **FAILS** — same line, `AssertionError: 300 != 500` (`logs/repro_poker_c6xp_before.log`) | **passes** — coins **500**, xp **18**, points 20, single cash-out row (`logs/repro_poker_c6xp_after.log`). Attempt #1 aborts at the loud XP award, attempt #2 is reaped, attempt #3 lands cleanly. |
| combined double-abort rig (C6, all three failures) | **FAILS** — `AssertionError: 300 != 500`, coins **300**, xp 0, points 0 (`logs/repro_poker_c6_before.log`). Attempts #1/#2 abort loud, attempt #3 is reaped — budget exhausted. | — (not a pass, and not a fudge: the loud failures each correctly consume one of the three settle attempts, so three forced failures leave no clean attempt — the test ends at 300, correctly aborted, not double-paid. The split rigs above are the after-proof for each half. This is the same caveat slice 190 recorded for roulette.) |
| baseline profile (no abort) | coins 500, xp 18, points 20, games_played 1, single cash-out row (`logs/baseline_poker_before.log` — see note below) | identical — coins **500**, xp 18, points 20, games_played 1, single cash-out row (`logs/baseline_poker_after.log`) |

Note: the baseline probe is a no-fault run, so the fix cannot
change its numbers — it was run once, on the final code, and
the before column is the same profile as printed by every
before-phase rig that landed cleanly (reap, path-a, C1, C2, C3
before-runs all end at coins 500, xp 18, points 20, single
cash-out row).

### Regression rigs — slices 188–190, re-run on the final code

All re-pointed at this worktree (`s190_repro_*.py`); every
one passes, so the unwind change does not regress the
single-abort or reason paths:

| Rig | After |
|---|---|
| slice-188 personal-wallet reap (slots) | **passes** — final coins **1080**, payout row present (`logs/s190_repro_slots_personal_after.log`) |
| slice-189 group reap (slots estate) | **passes** — estate **1200**, single `(400, 'game:slots slots payout')` entry (`logs/s190_repro_slots_group_after.log`) |
| slice-189 reason-preservation rig (all shapes) | **ALL PASS** (`logs/s190_repro_reasons_after.log`) |
| slice-190 roulette reap (path b) | **passes** — `mark_applied` calls 2 (`logs/s190_repro_roulette_after.log`; the `case.engine` AttributeError in its post-read is the rig's pre-existing quirk, identical in slice 190's own after-log) |
| slice-190 roulette path-a abort | **passes** — coins **100**, single refund row (`logs/s190_repro_path_a_after.log`) |
| slice-190 roulette C1 swallowed credit | **passes** — coins **100** (`logs/s190_repro_swallowed_credit_after.log`) |
| slice-190 roulette C2 deferred read | **passes** — coins **100** (`logs/s190_repro_defer_read_after.log`) |
| slice-190 roulette C3 deferred write | **passes** — coins **100** (`logs/s190_repro_defer_write_after.log`) |
| slice-190 roulette C6-coins split | **passes** — coins **100** (`logs/s190_repro_double_pay_c6coins_after.log`) |
| slice-190 roulette C6-xp split | **passes** — coins **100**, xp **12** (`logs/s190_repro_double_pay_c6xp_after.log`) |

### The file — `tests/test_wager_integrity.py` (25 tests)

| | before | after |
|---|---|---|
| plain (no `NM_HOME`) | **25 / 0 / 0** (slice 190's after-run on this base — the valid baseline, since slice 190 changed only production code and census docs) | **25 / 0 / 0** (`file_plain_after.xml`) |
| isolated (`NM_HOME` set) | **25 / 0 / 0** (same baseline) | **25 / 0 / 0** (`file_iso_after.xml`) |

### Neighbours — standard 9-file set (249 tests)

`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_batchb_registry_identity.py`, `test_finance_standalone.py`,
`test_fix17_weaknesses.py`, `test_layering.py`,
`test_slots_quickstart.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (slice 190 after-runs on this base) | after (worktree) |
|---|---|---|
| plain (no `NM_HOME`) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_plain_after_1/2/3.xml`) |
| isolated (`NM_HOME` set) | **248 / 0 / 1** ×3 | **248 / 0 / 1** ×3 (`neigh_iso_after_1/2/3.xml`) |
| skip (all runs) | `test_9_boomplay_search_live` (live Boomplay search unavailable) | `test_9_boomplay_search_live` (same skip in every run) |

The plain after runs rewrote the same four real-home paths
(their mtimes advanced to the run: `failures/agency.json`,
`failures/media-download-failures.json`,
`failures/tools.registry.json`, `planning/world_graph.db` —
plain runs only; isolated runs change 0 paths); the planning
journal stays ABSENT.

### Ruff on the touched file

Base counts via `git show 21d64bce:<path>` piped to ruff with
`--stdin-filename`, vs the worktree file after the edit.

| File | base | after |
|---|---|---|
| `nomorals/games/engine.py` | 22 | 22 — identical finding set (same codes, messages) |

All findings are pre-existing and untouched.

### Census — counts moved, docs updated

The edit adds counted code lines, so the regen
(`regen_census.py`, slice-142 one-step, `logs/regen.txt`)
moves the totals: test functions **53,265**, test files 2,556,
total files 5,863, total lines **2,262,083 → 2,262,095**
(+12), `nomorals/` lines **1,472,069 → 1,472,081** (+12).
README updated in its 3 spots and `docs/SUITE_RUNTIME.md`
in its measured-shape block, date/branch → 2026-12-19
`feat/games-classes-improve-slice191`, in the same commit; no
.py file was added or removed between the regen and the
commit. `tests/test_stale_numbers.py` passes **7/7** after
(run together with the slice-169 guard test,
`tests/test_lazy_constants_guard.py` 4/4 — 11/11 in
`stale_guard_after.xml`).

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s191/nmhome-doctor`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s191/tmp` — one
attempt, **exit 0**, 16:42:09 → 16:46:20 UTC (**251s**),
**14 ✓ / 8 ✗** (`logs/doctor.log`, `logs/doctor.time`). No
tracebacks. The 8 ✗ are the usual informational notes (no LLM
provider → scripted mock; native libs libvecsim/libmlptrain/
libbpe/libmemextract not built → pure-Python fallbacks;
frida/gdb not provisioned on this machine). Doctor is a health
report, NOT a boot — never claim "Devon: ready" from it.

## Leftovers

- **The wager flake** (`test_nonwager_loss_settle_is_byte_identical`)
  — untouched, needs its own investigation. Note for that
  slice: the double-abort shape is now covered for the wager
  path generally (the unwind is shared), so its diagnosis
  should start from the rigs here and prove which shape, if
  any, still bites — a non-wager settle has no wager guard to
  corrupt, so expect a different mechanism.
- **Craps shares the dict shape** — the fix closes the same
  double-abort hole for craps through the shared unwind, but
  `test_craps_buyin_and_quit_cashout` is not named flaky and
  was not rigged here; if it ever flakes, the double-abort
  rigs in this slice adapt directly (the C6-coins/C6-xp
  pattern with the craps test method).
- **Roulette night-mode settle-abort money gap (pre-existing,
  slices 189–190 leftover, still open):** `night_settled` /
  `night_payout` are NOT covered by slice 188's guard
  snapshot/unwind, so a transactional-purse night settle
  aborted mid-flight still loses the credit on retry. This
  slice did not need it: the target test is a DM poker table.
  The snapshot/unwind now copies dict values on restore as
  well as on snapshot, so a future night-shape extension gets
  the aliasing rule for free.
- **The plain neighbour run still rewrites four real-home paths**
  (agency / media-download / tools.registry failure journals and
  `planning/world_graph.db`) — correct plain-run behaviour (no
  `NM_HOME` means the real home *is* the default), carried from
  slices 181–190.
- **Observation, not a failure:** the after-loop's retry log
  carries a "transaction rollback failed: cannot rollback — no
  transaction is active" line and the before-loop log carries
  "game_players read failed … write lock held …" lines — the
  engine's designed settle-abort noise under rapid in-process
  iteration, recovered by the retry; recorded here so a future
  reader of the log is not surprised. The live trigger for two
  consecutive settle aborts on a loaded box is still
  unidentified — the most likely holders are a scheduler job's
  transaction or another chat's settle landing behind the
  credit's write. The fix does not depend on the trigger: ANY
  second abort now unwinds to the true pre-finish guard and
  re-pays exactly once.
- `test_commitments_household_honest_when_unmerged` and
  `tests/test_gapfix_camel.py` (3 chart/job tests) fail at base
  in this cell — pre-existing, unrelated, untouched (carried in
  slices 169–190's leftovers too).
- The old `~/.devon/` legacy-home sites remain (slices 165/166/
  179/180/181 scope notes) — untouched.
