# Slice 72: determinism fixes for the two order-dependent flaky tests

Base: `a8a600d` (slice 71 head), branch `feat/games-classes-improve-slice72`.
No production code touched — both failures were tests asserting things
about randomness they never controlled. No caps or limits involved.

## What each test pins

- `test_numberguess_hint_is_warm_cold_only`
  (`tests/test_games_slice15.py:328`, `EasyDeepeningTests`): the
  numberguess `hint` says only warm/cold (never the house number).
- `test_drawn_playable_card_plays_at_once`
  (`tests/test_games_slice47.py:222`, `UnoJustDrawnTests`): drawing a
  playable card in UNO offers it at once, the turn stays with Ana, and
  playing it spends it (`just_drawn` cleared, card out of the hand).

## Baseline flakiness (pristine base a8a600d)

Single pytest runs on the pristine base passed (slice15 alone 76,
slice47 alone 42, both files together in both orders 118 each,
neighbours slice1+39+15+47 202) — the flakes are ~3%, so one run
usually passes. They were reproduced with a seed probe that replays
each test method in-process with a fresh engine, re-seeding the global
`random` module before each run to simulate different test orders
(`cap-sweep-scratch/s72/probe_flakes.py`, 300 iterations each):

- numberguess: **11/300 fail**.
- uno: **8/300 fail**.

### Numberguess failure output (probe, iters 46, 112, 186, …)

```
'5' unexpectedly found in 'guess first — then a hint can tell you
warmer or colder. (hint costs 15 score points.)'
state={...'p_secret': 50, 'a_secret': 5, ... 'last_guess': None, ...}
```

Failing secrets were 1, 5 and 15 — every failure is the second
assertion, `assertNotIn(str(room.state["a_secret"]), text)`.

### Uno failure output (probe, iters 62, 94, 97, …)

```
'red 7' unexpectedly found in ['green 1', 'wild draw4', 'red 7']
```

Ana's hand at the end holds the drawn "red 7" again, plus the
forgotten-UNO penalty card.

## Root cause — verdicts separately

### 1. Numberguess: the TEST never guessed (test-side fix)

The old test never exercised the warm/cold hint it names. Its first
move `"50"` is consumed as the pick (phase `"pick"` sets `p_secret`
and draws `a_secret` from `mind.rng`, phase → `"battle"`,
`last_guess` stays `None`), so `"hint"` only ever hits the
guess-first branch — whose text contains `"15"`, the hint cost. The
`assertNotIn(str(a_secret), text)` substring check then fails
whenever the secret is 1, 5 or 15 (3% expected, 11/300 observed).
`a_secret` is an entropy draw by design: `GameMind.rng` is
`random.Random(None)` (`nomorals/games/ai.py:67`, fresh per engine),
and `Room.seed` comes from the global `random` module
(`nomorals/games/games/base.py:82`) — the slice-71 finding, verified
here by probe rather than assumed. Production is correct throughout:
the guess-first text and the 15-point cost are the documented
behaviour; nothing leaks the secret.

Fix: the test now rigs the secret and plays a real guess. After the
pick (`"37"` — the house bisection after a guess is 50, so the game
stays live), `room.state["a_secret"] = 42`: 42 appears in neither the
guess-first text (its only number is the 15-point cost) nor the real
hint (guess 10, window 11–100, cost 15). The test pins the guess-first
branch explicitly first, then guesses `"10"` and asserts the real
hint (`"your 10 was warm — the window is 11–100"`) names warm/cold
and contains no `"42"`. No assertion was deleted or weakened: the old
warm/cold assertion passed vacuously via `"warmer"` in the guess-first
text; it now passes on the genuine warm/cold hint, and the no-leak
assertion is now exact instead of a 3% lottery. (In general a window
bound can coincide with a secret's digits — e.g. secret 11, guess 10
→ window "11–100" — which is why the secret must be rigged to a
value absent from the hint's numbers, not asserted against an
entropy draw.)

### 2. Uno: the TEST under-rigged its draw pile (test-side fix)

Production behaviour is correct UNO throughout: a drawn playable card
plays at once (`_do_draw`, `cards.py:477`), and playing it with one
card left and no `"uno"` draws the forgotten-UNO +2 off the same pile
(`_apply_play`, `cards.py:378`). The test's `_rig_draw` rigged only
the drawn card, leaving the rest of the pile as setup shuffled it —
so the +2 penalty could pull the deck's second `"red 7"` straight
back into Ana's hand and break the final `assertNotIn("red 7",
hand)` (8/300). Same verdict class as slice 71's Uno fix.

Fix: `_rig_draw` now also rigs the two cards under the drawn one as
`"blue 3"` / `"green 4"` — neither the drawn card nor playable on
the rigged top `"red 9"` — so the penalty (and a house draw after an
unplayable draw) is deterministic. The other `_rig_draw` callers are
unaffected in behaviour: their assertions never depended on deeper
pile cards, and `test_drawn_unplayable_card_ends_turn_as_before`
actually gets more deterministic, since a house draw now pulls an
unplayable card instead of a shuffled one.

## After the fix

- Seed probe, same 300 iterations each: **0/300 both** (was 11/300
  and 8/300). (One probe run was killed mid-flight by a VM/runtime
  restart and left an empty log; it was re-run with unbuffered
  output — the 0/300 numbers are from the completed re-run.)
- Both files, each order, 3x each: **12/12 pass** — slice15 alone
  3x (76 tests), slice47 alone 3x (42), 15→47 3x (118), 47→15 3x
  (118).
- Neighbours after the fix (slice1+39+15+47): **202 pass**, matching
  the pristine-base 202.
- `ruff check` on the two touched files: 45 errors, all pre-existing
  (import sorting and similar at untouched lines); none on the
  changed hunks, left alone as out of scope.

## Boot result

`python -m nomorals doctor` in an isolated `NM_HOME` (fresh temp
dir): **exit 0**. It prints `NoMorals Core 0.1.0 profile=workstation`,
a fresh database with integrity ok, disk ok, and an optional-package
/ engine checklist (14 ✓ / 8 ✗ — the ✗ are unprovisioned optional
engines such as Ghidra, JDK, unblob, frida, gdb on this VM,
pre-existing). `doctor` does NOT print "Devon: ready" — no ready
claim is made from it.

## Leftovers

- Live-box proof (Telegram taps, user's Windows box) is still owed,
  as for every slice — this VM only.
- No production changes, no new caps, no weakened assertions.
