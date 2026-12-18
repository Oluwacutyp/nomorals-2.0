# CAPS SWEEP — SLICE 107

Slice-106 leftover: the same class of stale plain-text `coins`
expectation in two more files — `tests/test_slots_quickstart.py`
and `tests/test_wager_integrity.py`.

Base: `a8a54ab1` (slice 106). Branch:
`feat/games-classes-improve-slice107`. Scope: the 20 failures in
those two files, diagnosed one by one. No production code touched
(`git diff -- nomorals/` is empty).

## The 20 failing tests (reproduced at base, before any edit)

42 tests total across the two files (17 + 25). Before: **22 passed
/ 20 failed**. The failures split into four classes — the "same
class" claim in the task was only partly right, and each failure
was diagnosed before changing anything:

### Class A — stale plain-text `coins` in rendered money lines (slice-106 class)

Production renders 🪙 everywhere; the tests expected plain
`coins`. The amounts were already right in every case — only the
format was stale. Real rendered forms (from the base failure
output):

| Test | Expected (stale) | Actually rendered |
|---|---|---|
| qs `test_fresh_table_bets_and_spins_in_one_command` (:123) | `bet set to 200 coins — taken from your balance (300 left)` | `bet set to 🪙 200 — taken from your balance (300 left)` |
| qs `test_open_table_rebets_and_spins` (:145–146) | `bet set to 500 coins`; `🪙 Ada: +500 coins (slots paid 2x on 500)` | `bet set to 🪙 500`; `Ada: +500 🪙 (slots paid 2x on 500)` |
| qs `test_open_table_losing_spin_consumes_the_escrow` (:153–154) | `no match — you lose 200 coins.`; `🪙 Ada: -200 coins (slots wager lost)` | `no match — you lose 🪙 200.`; `Ada: -200 🪙 (slots wager lost)` |
| qs `test_insufficient_balance_refuses_and_leaves_no_room` (:159) | `bet is 2000 coins — your balance is 500` | `bet is 🪙 2000 — your balance is 🪙 500 in the game wallet, not enough` |
| qs `test_group_quickstart_moves_estate_money_exactly` (:228) | `bet set to 200 coins — taken from your balance (800 left)` | `bet set to 🪙 200 — taken from your balance (800 left)` |
| qs `test_group_open_table_forced_win_pays_the_estate` (:248) | `🪙 Ada: +200 coins (slots paid 2x on 200)` | `Ada: +200 🪙 (slots paid 2x on 200)` |
| qs `test_amount_deals_a_hand_at_that_stake` (:300) | `bet: 50 coins` | `bet: 🪙 50 — staked from your balance` |
| qs `test_amount_the_purse_cant_cover_refuses_cleanly` (:306) | `blackjack stakes 500 coins` | `blackjack stakes 🪙 500 — Ada has 100 in the game wallet. …` |
| wager `test_bet_debits_journals_and_settles_from_escrow` (:115, :124, :134–135) | `your balance: 500 coins`; `bet set to 200 coins …`; `no match — you lose 200 coins.`; `🪙 Ada: -200 coins (slots wager lost)` | `your balance: 🪙 500 (game wallet)`; `bet set to 🪙 200 …`; `no match — you lose 🪙 200.`; `Ada: -200 🪙 (slots wager lost)` |
| wager `test_two_match_returns_the_bet` (:156) | `🪙 Ada: +0 coins (slots — bet returned)` | `Ada: +0 🪙 (slots — bet returned)` |
| wager `test_spin_stakes_the_standing_bet` (:173) | `🪙 Ada: +10 coins (slots paid 2x on 10)` | `Ada: +10 🪙 (slots paid 2x on 10)` |
| wager `test_nonwager_loss_settle_is_byte_identical` (:258) | `🪙 Ada: +15 coins (participation)` | `Ada: +15 🪙 (participation)` |
| wager `test_roulette_bet_escrows_and_quit_refunds` (:221) | `your balance: 100 coins` | `your balance: 🪙 100 (game wallet)` |
| wager `test_group_slots_lifecycle_against_the_estate` (:536, :548) | `your balance: 1000 coins`; `🪙 Ada: +200 coins (slots paid 2x on 200)` | `your balance: 🪙 1000 (group purse)`; `Ada: +200 🪙 (slots paid 2x on 200)` |
| wager `test_bet_then_leave_refunds_the_escrow` (:192) | `70-coin slots bet was refunded` | `Ada's 🪙 70 slots bet was refunded.` |

Production sources: the settle line is the slice-106 renderer
(`engine.py:3159`, `"{name}: {coins:+} 🪙 ({why})"`); the bet/balance
lines come from `nomorals/games/games/casino.py:42`
(`your balance: 🪙 {n} ({purse.name})` — "game wallet" in DM,
"group purse" in groups) and the game verbs themselves; the leave
refund is `casino.py:1204`
(`f"{player.name}'s 🪙 {escrow} slots bet was refunded."`, same
shape for blackjack `:480` and roulette `:920`). No production
code parses payouts back out of rendered text, and no production
code emits `"+N coins (...)"` — the machine-readable record is the
structured settle receipt and the wallet journal, as in slice 106.

### Class B — other stale rendered text (same drift family, not `coins`)

| Test | Expected (stale) | Actually rendered |
|---|---|---|
| qs `test_junk_amounts_fall_back_to_the_plain_start` (:175) | `slots — bet and spin:` | `🎮 slots — the fruit machine:` |
| qs `test_no_amount_start_is_unchanged` (:186) | `slots — bet and spin:` | `🎮 slots — the fruit machine:` |
| wager `test_bet_debits_…` (:137–138) | `-200 score`; `300c` | `-𝟚𝟘𝟘 score`; `🪙 𝟛𝟘𝟘` |
| wager `test_card_renders_score_and_purse_balance` (:482–483) | `-20000 score`; `300c` | `-𝟚𝟘𝟘𝟘𝟘 score`; `🪙 𝟛𝟘𝟘` |
| wager `test_group_slots_lifecycle_…` (:549) | `1200c` | `🪙 𝟙𝟚𝟘𝟘` |

The start-panel header is `casino.py:1024`
(`f"slots — the {theme} machine:\n"`, theme `fruit`); the string
`"slots — bet and spin:"` exists nowhere in production. The final
card renders score and balance in styled digits (mathematical
bold) — the deliberate designed card format, pervasive in every
settle reply. Re-pinned to the real rendering, same as class A.

### Class C — stale expected AMOUNTS: the First Blood quest (+80)

Three amount assertions (plus two latent ones) were wrong, not
just mis-formatted — because a slots win now also completes the
**First Blood** season quest and pays **+80 🪙** into the purse:

- wager `test_spin_stakes_the_standing_bet` (:172):
  `190 != 110` — 100 seed − 10 bet + 20 payout + 80 quest.
- qs `test_open_table_rebets_and_spins` (:147): coins were 1080,
  not 1000 — 500 − 100 + 100 − 500 + 1000 + 80.
- qs `test_fresh_table_bets_and_spins_in_one_command` (:135):
  the win-total tuple `(300, 500, 700, 1300, 2300, 20300)` missed
  the +80 on every winning line (a win is always Ada's first of
  the season on a fresh DB).
- Latent: wager `test_group_slots_lifecycle_…` (:556, :562) and qs
  `test_group_quickstart_moves_estate_money_exactly` (:241)
  asserted the personal games wallet stays 0 through a group
  wager — true for the wager legs, but a group slots win still
  credits the +80 quest to the **personal** wallet (the estate
  journal still holds exactly the wager legs).

This is deliberate production behaviour, not a defect, verified
live (probes in `~/workspace/cap-sweep-scratch/s107/probe.py`,
`probe2.py`):

- `game_quests.py:172` — `generic-wins-1` "First Blood", "Win 1
  game this season", reward 80.
- `engine.py:3638-3660` — every finished game feeds the quest
  bridge; "completed quests pay coins on the spot".
- `record_game_finish` pays via `store.add_coins(player, coins,
  reason=f"quest:{qid}")`, journaled in `game_wallet` — the
  forced-cherries probe showed wallet rows
  `[(80, 'quest:slots-generic-wins-1'), (400, 'game:slots slots
  payout'), (-200, 'game:slots slots bet'), (500, 'seed funding')]`
  and store 780; the group probe showed estate 1200 (wager only)
  with personal store 80 (quest only).
- The settle message itself announces it:
  `🎯 Ada completed the First Blood quest (slots) — +80 🪙`, and
  the final card shows the balance including it. This matches the
  slice-106 novelty precedent (+50 novelty inside the 265 settle).

Fix: test-side, the expected amounts now include the quest credit
(110 → 190 with the quest row asserted in the journal; 1000 →
1080; tuple → `(300, 500, 780, 1380, 2380, 20380)`; group
lifecycle store 0 → 80 after the forced win; group quickstart
store `(0, 80)` since its spin is random — 0 on loss/draw, 80 on
a first win).

### Class D — stale contract: first-timer starter coins replace the broke-player refusal

| Test | Old expectation | Real behaviour |
|---|---|---|
| wager `test_blackjack_start_requires_the_stake` (:200) | `engine.start` raises `ValueError`, `"blackjack stakes 10 coins"`, no room, 0 coins | start succeeds; BOB gets +200 starter coins, stake 10 debited, hand dealt, balance 190, room live |
| wager `test_group_blackjack_start_checks_the_estate` (:563) | `ValueError`, estate stays 5 | start succeeds; estate 5 + 200 grant − 10 stake = 195, hand dealt, room live, sink untouched |

Deliberate production behaviour, not a defect:

- `engine.py:1580-1590` — a buy-in refusal at 0 balance is "the
  first-timer trap: grant the once-ever starter coins and deal
  the table once, instead of turning a new player away".
- `engine.py:1390` `_grant_starter_once` + `economy.py:380`
  `STARTER_COINS = 200` — once per player ever (DB table
  `starter_coins_granted` + in-memory set), only when
  `games_played == 0` and `coins == 0`.
- Arrived in `d1963a5e` (Games slice 1) — an established
  contract, not a recent regression; the refusal message itself
  advertises it ("First-timers get starter coins on their first
  casino try", `casino.py:175`).

Fix: test-side, re-pinned to the new contract — the stake is
still required (escrow 10 taken, hand dealt at the house stake),
it is just funded by the grant instead of refused. The test
names are kept: they still pin that blackjack start requires the
stake. The now-unused `import pytest` was removed from
`test_wager_integrity.py`.

## Decision: fix the test side

As in slice 106: the 🪙 / styled-digits rendering is the
deliberate designed format, nobody consumes the plain-text form,
the quest credit and the starter-coins grant are deliberate
production behaviour with their own tests' worth of evidence, and
the amounts/reasons were correct once the quest credit is
counted. So the stale side is the tests. No production change, no
dual format, no new convention.

## What changed

Two files only (+99/−48, production byte-identical):

- `tests/test_slots_quickstart.py` — 10 re-pins: 🪙 bet/balance/
  settle lines, the fruit-machine header, the quest-adjusted win
  totals (tuple + 1080), the group quickstart `(0, 80)` wallet
  allowance.
- `tests/test_wager_integrity.py` — the same re-pins plus the
  styled-digit card assertions, the quest-row journal assertion
  (110 → 190), the leave-refund line, the two blackjack-start
  rewrites to the starter-coins contract, and the removed unused
  `import pytest`.

Every re-pinned expectation pins the 🪙 / styled rendering as
part of the contract, so a future production revert to plain
`coins` (or plain digits) fails loudly here.

## Before / after numbers

`tests/test_slots_quickstart.py` (17) + `tests/test_wager_integrity.py` (25) — 42 tests total:

- Before (base `a8a54ab1`): **22 passed / 20 failed** — the 20
  names in the table above (10 in quickstart, 10 in
  wager_integrity), recorded in
  `~/workspace/cap-sweep-scratch/s107/base_both.log`.
- After: **42 passed / 0 failed** (exit 0). Failure count drops
  by exactly 20, zero new failures — verified by diffing the
  failure-name lists, not just counts.
- Reverse order (wager_integrity first): **42 passed**, exit 0.
- Repeat forward run: **42 passed**, exit 0 (the random-spin
  tests — `test_fresh_table_…`, `test_group_quickstart_…` — pass
  across runs with the quest-adjusted totals).

Honest base note, as in slice 106: the re-pins pin behaviour that
was already correct at base — production is byte-identical, so
the new tests pass against base production code. The old tests
failed at base; the new tests pass at base because the production
behaviour they pin was never broken. No fail-on-base / pass-after
production demonstration applies here, since nothing
production-side changed.

Neighbour sets (re-measured, not trusted from memory):

- `tests/test_world_prosperity.py` — 29/0 before and after
  (slice-106 numbers reproduced).
- 5-file neighbour set from slice 105
  (`test_agency_adapters_proactive.py`,
  `test_agency_authority.py`, `test_fix17_weaknesses.py`,
  `test_batchb_registry_identity.py`, `test_layering.py`) —
  **130 passed / 4 failed** before and after, identical
  failure-name list:
  `test_9_boomplay_search_live`, `test_16_layering_green`,
  `test_dynamic_imports_are_frozen`, `test_no_upward_imports`.

## Survey — other stale plain-text `coins` expectations

One grep over the whole test suite for `+N coins` / `-N coins` /
`coins (` in assertions/expectations:

- No other matches. The only other hit is a comment in
  `tests/test_games_house_winner.py:78` ("coins render 🪙 (owner
  order 2026-12-03) — `"+15 coins"` is the replaced state, not
  the format") — and that file already asserts the 🪙 form
  (`"+15 🪙 (participation)"`). Nothing else to re-pin; no
  leftovers from the survey.

## Ruff

Touched files: **1 error before, 1 error after** — unchanged.
The 1 is pre-existing and untouched by this slice: `I001`
import-block sorting in `tests/test_slots_quickstart.py:21`.
`tests/test_wager_integrity.py` is clean (the removed unused
`pytest` import added no new error).

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s107/nm-home-doctor`), worktree
copy verified (`nomorals.__file__` =
`/home/hatch/workspace/nomorals-2.0-gc-s107/nomorals/__init__.py`):

- **First attempt: killed by a runtime restart** ~2m15s in —
  partial log only (up to "Error Intelligence System
  initialized"), no exit code, no result. Infra kill, not a
  doctor failure.
- **Retry: exit 0**, ~4.2 min. Printed the health report:
  `NoMorals Core 0.1.0 profile=workstation`, fresh DB
  (`schema v0, 0 tables, integrity ok`), disk ok, Python 3.12.3.
  No traceback, no errors.
- The report's 8 `✗` entries are the same class as slice 106
  (php-web, temurin-jdk, ghidra-headless, unblob, binwalk,
  tshark, frida, gdb — "not provisioned on this machine yet —
  provisions on demand" items on a fresh isolated home), plus
  the scripted-mock LLM provider warning (no provider configured
  in the isolated home). None is a failure of this slice.
- Doctor is a health report, NOT a boot — it does not print
  "Devon: ready", and none is claimed here.

## Leftovers (not touched)

- Neighbour-set failures (pre-existing, other areas):
  `test_9_boomplay_search_live` (live site),
  `test_16_layering_green` / 81 upward-import violations / 6
  dynamic imports.
- Ruff's 1 pre-existing `I001` in `tests/test_slots_quickstart.py`.
- Live verification on the user's box is still owed for the
  re-pinned behaviour the same way as slice 106 (real Telegram
  taps through a slots win / blackjack first-timer start), since
  this cell only proves the engine-level rendering.
