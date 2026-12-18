# Slice 71: determinism fixes for the two flaky skip tests

Base: `fdaf8d0` (slice 70 head), branch `feat/games-classes-improve-slice71`.
No production code touched — both failures were tests asserting things
about randomness they never controlled. No caps or limits involved.

## What each test pins

- `test_trivia_skip_is_a_real_move` (`tests/test_games_slice1.py:226`,
  `MoveButtonTests`): "skip" in trivia is a real move — the skipper loses
  no life, the round advances (`round >= 1`), and the reply says "skips".
- `test_skip_jumps_a_seat` (`tests/test_games_slice39.py:234`,
  `UnoRulesTests`): Ana plays "red skip", House 1 (the skipped seat) never
  acts, House 2 draws a card instead.

## Baseline flakiness (pristine base fdaf8d0)

Both tests flip pass/fail with what ran before them in the process — the
shared cause is unseeded randomness, not leaked game state: `Room.seed`
is drawn from the global `random` module at construction
(`nomorals/games/games/base.py:84`, `random.randrange(2 ** 31)`), and the
house brain's rng is entropy-seeded per engine
(`nomorals/games/ai.py:67`, `random.Random(None)`; `engine.py:428`
creates it with no seed). Nothing leaks between games — each room gets
its own rng stream — but neither test controlled the random inputs its
assertions depended on, so each pytest process (fresh entropy seed)
rolled different dice.

- Combined files, both orders, 3x each (84 tests/run): 5/6 pass, 1 fail —
  run 2 (slice39 then slice1) failed on `test_trivia_skip_is_a_real_move`.
- Trivia test alone, 12x: **4 fails** (runs 1, 2, 7, 10).
- Uno test alone, 12x: **0 fails** — it needs the combined-file context
  to land on a bad shuffle, so it was reproduced with a seed probe instead.

### Trivia failure output (logs/trivia_1.log)

```
AssertionError: {'telegram:u1': 3, 'ai:trivia:0': 2} != {'telegram:u1': 3, 'ai:trivia:0': 3}
tests/test_games_slice1.py:232: AssertionError   # assertEqual(room.state["lives"], lives)
```

### Uno failure output (probe, `cap-sweep-scratch/s71/probe_uno_seed.py`)

Seeding the global `random` module first and replaying the test's exact
setup found failing seeds **6, 9, 16, 23, 54** in 0..199. Seed 6:

```
Ana plays **red skip** — next seat skipped.
🤫 Ana forgot to call UNO — +2 (3 cards now).
House 2 draws a card (2 cards now).
🎴 the drawn **yellow skip** plays — play it now, or 'pass' to keep it and end the turn.
House 2 plays **yellow skip** — next seat skipped.
☝️ House 2: UNO!
House 1 plays **yellow 1**.
🏁 House 1 goes out — UNO! ...
```

Draw pile top 6 before the move: `['red draw2', 'green 1', 'yellow 0',
'yellow skip', 'yellow 7', 'blue 8']` — popped from the end, Ana's
forgotten-UNO penalty takes 'blue 8' and 'yellow 7', House 2 draws
'yellow skip'.

## Root cause — verdicts separately

### 1. Trivia: the TEST over-pinned (test-side fix)

The skip itself never touches lives — `TriviaRoyaleGame.on_move`'s skip
branch (`nomorals/games/games/easy.py:2483`) only resets the streak and
deals the next question. The failure is the house seat: after Ana's skip
the engine pumps the AI turn, and the house answers at 80% confidence
(`mind.rng.random() < 0.8`, `easy.py:2538`) — a fumble costs it a life.
The old assertion compared the WHOLE lives dict, so it pinned the
house's luck as well as the skipper's. Evidence: every baseline failure
shows Ana at 3 lives and only `ai:trivia:0` dropping 3 → 2.

The old expectation "the house loses no life on Ana's skip" was never a
real guarantee — the house plays its own turn by design — so the
assertion is narrowed to what the test's name pins, the skipper:

```python
self.assertEqual(room.state["lives"][ANA.key], lives[ANA.key])
```

No assertion was deleted and none weakened in substance: the "skips" and
`round >= 1` assertions are unchanged, and the lives check still pins
exactly "the skipper loses no life". Seeding the mind instead was
rejected: the mind rng is consumed by many games' setups, so a seed
would pin the house's luck rather than the skip's contract and would
break again the moment any earlier draw is added.

### 2. Uno: the TEST under-rigged its table (test-side fix)

Production behaviour is correct UNO throughout: the drawn card plays
(`_do_draw`, `cards.py:477`), a played skip skips the next seat
(`_apply_play`, `cards.py:349`), and the turn lands on House 1. The
test's `_set_table` rigged hands and discard but left the draw pile as
setup shuffled it, so the pin "House 1 never acts" only held when House
2's drawn card happened not to play (a skip of any colour, or a red
reverse, plays and brings House 1 in — ~10 of the ~86 remaining cards).

Fix: `_set_table` gains an optional `draw=` parameter, and the test rigs
the pile — cards pop from the end, so the first two go to Ana's
forgotten-UNO penalty and the third is House 2's draw, all three
unplayable against top "red skip" (not red, not a skip, not wild):

```python
draw=["blue 3", "green 4", "yellow 5", "blue 7", "green 8"]
```

The `draw` parameter defaults to `None` (pile untouched), so every other
`_set_table` caller is unaffected.

## After the fix

- Trivia test alone, 12x: **12 pass, 0 fail** (was 8/4).
- Uno test alone, 12x: **12 pass, 0 fail** (was 12/0 alone).
- Seed probe replaying the real test method over seeds 0..199:
  **0 failing seeds** (was 6, 9, 16, 23, 54).
- Both files together, both orders, 3x each (84 tests/run): **6/6 pass**.
- Neighbours after the fix: `test_games_slice15.py` 76 pass,
  `test_games_slice40.py` 37 pass, `test_games_slice47.py` 42 pass
  (all trivia/Uno-adjacent files; no baseline needed — all green, and
  the change is confined to the two test files).
- `ruff check` on both touched files: **12 errors, identical to the
  pristine base** (unused imports, import sorting, `SIM105`, `B007`,
  `F841`) — all pre-existing, none introduced here.
- Boot: `python -m nomorals doctor` in a fresh `NM_HOME`, exit code
  **0**. It does not print "Devon: ready" (doctor is a capability
  census, not a boot). 14 checks ✓, 8 ✗ — all "not provisioned on this
  machine yet — provisions on demand" (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb). Full log:
  `~/workspace/cap-sweep-scratch/s71/logs/doctor.log`.

## Files changed

- `tests/test_games_slice1.py` — trivia lives assertion scoped to the
  skipper, with a comment citing the evidence.
- `tests/test_games_slice39.py` — `_set_table` gains optional `draw=`;
  `test_skip_jumps_a_seat` rigs the draw pile, with a comment citing the
  probe evidence.

## Leftovers

- `GameMind` is entropy-seeded per engine and `Room.seed` comes from the
  global random stream — deliberate for live play (an unpredictable
  house, unguessable deals), so any future test whose assertion depends
  on house luck or deck order must rig its own inputs the way these two
  now do. No production change was warranted here; both failures were
  the tests assuming determinism they never set up.
- No live-box proof (Telegram/WhatsApp taps, user's Windows box) — VM
  only, as always.
