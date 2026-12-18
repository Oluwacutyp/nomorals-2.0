# CAPS SWEEP — SLICE 106

Slice-103 leftover: `tests/test_world_prosperity.py` — 3 settlement
failures, message-format / test-regex mismatch.

Base: `702f7d8b` (slice 105). Branch: `feat/games-classes-improve-slice106`.
Scope: the 3 settlement tests only, plus the shared helper
`coin_payout_from` they all use. No production code touched.

## The 3 failing tests (reproduced at base, before any edit)

All three fail identically — the helper raises, not an amount assertion:

| Test | Exact assertion error |
|---|---|
| `WorldSettlementTests::test_quit_360_day_town_pays_prosperity` | `AssertionError: no coin payout in: [...]` (`coin_payout_from`, line 71) |
| `WorldSettlementTests::test_quit_new_town_pays_small_settlement` | `AssertionError: no coin payout in: [...]` (same line) |
| `WorldSettlementTests::test_other_games_still_draw_on_quit` | `AssertionError: no coin payout in: [...]` (same line) |

The rendered messages were present and correct in every case; only the
extraction failed. What the engine actually emitted:

- 360-day town: `Ada: +265 🪙 (town settled 40 + prosperity +175 + x1 normal + novelty 50)`
- new town: `Ada: +92 🪙 (town settled 40 + prosperity +2 + x1 normal + novelty 50)`
- rps draw: `Ada: +25 🪙 (draw)`

The helper's regex was `r"\+(\d+) coins \((.*)\)"` — it expects the
plain-text word `coins`; production renders the coin emoji `🪙`.
The amounts themselves were already right (265 > 100; 92 in [40, 100);
draw exactly (25, "draw")), so this was never a payout-amount bug.

## Diagnosis — which side is wrong

### 1. Where the message is produced

`nomorals/games/engine.py:3159` (`GameEngine._finish_inner`, the single
finish-settle renderer every `quit` goes through):

```python
msgs.append(f"{p.name}: {coins:+} 🪙 "
            f"({coin_why})")
```

The replay path renders the identical form (`engine.py:3010`:
`f"{p.name}: {r_coins:+} 🪙 ({rec.get('why') or 'settled'})"`), so the
🪙 form is the contract in both live and replay settles. The 🪙
rendering is pervasive across the engine (`:1496`, `:1588`, `:2322`,
`:3010`, `:3150`, `:3159`, `:3407` …) and across
`nomorals/agents/partner/runtime_games.py` — it is the deliberate,
designed system-message format (designed messages carry emojis per the
user's rules), not a recent change. The `why` strings come from the
game hooks (`WorldGame.coin_payout` in
`nomorals/games/games/ambitious.py:1110` returns
`"town settled 40 + prosperity +175 + x1 normal"`, etc.); the engine
only wraps them in the `+N 🪙 (...)` line.

### 2. Who else consumes the message

Nobody consumes the plain-text form, in production or in tests:

- `coin_payout_from` is used only by these 3 tests in this one file.
- No production code parses payout amounts back out of rendered text:
  no `re.search`/`re.match` on coins anywhere under `nomorals/games/`.
  The machine-readable record is the structured settle receipt
  (`engine.py:3164-3172`: `coins` / `why` / `points` / `score` /
  `won`), not the rendered line.
- A grep for `coins (` across `nomorals/` finds only docstrings,
  comments, and the `why` strings themselves. No production code
  anywhere emits `"+N coins (...)"` — that string does not exist in
  the codebase.
- Corroboration: `tests/test_slots_quickstart.py` and
  `tests/test_wager_integrity.py` expect a different stale plain-text
  form (`"🪙 Ada: +500 coins (slots paid 2x on 500)"`), which no
  production code emits either — those files fail at base too, in the
  same way (e.g. the engine actually renders
  `Ada: +500 🪙 (slots paid 2x on 500)`). They are out of scope for
  this slice, but they confirm the direction of the drift: production
  renders 🪙 everywhere; several test files still expect plain `coins`.

### 3. Git history

- `git log -S '{coins:+} 🪙' -- nomorals/games/engine.py` and
  `git log -S 'coin_payout_from' -- tests/test_world_prosperity.py`
  both bottom out at the squashed root commit `e6a9545e` (2026-12-08):
  the 🪙 finish line and the plain-text regex arrived together, so no
  "which side changed last" ordering exists. The mismatch was born
  with the test file — the regex was written against an imagined
  plain-text format production never emitted, not against a later
  production regression.
- `git blame` agrees: `engine.py:3159-3160` and the regex
  (`test_world_prosperity.py:66-72`) are both untouched since that
  root import.

### 4. The tests' intent

Each test proves the payout **amount and reason** (and, for the
360-day case, the ledger/wins bookkeeping) — the regex is only the
extraction mechanism:

- 360-day town: score ≥ 500, coins > 100, `"prosperity"` in why,
  ledger credited, `wins == 1`, `draws == 0`.
- new town: coins in [40, 100), `"town settled"` in why.
- rps quit: exactly `(25, "draw")` — the standard flow is untouched
  by the world hooks.

### Decision: fix the test side

The 🪙 rendering is the deliberate designed format, nothing depends on
plain-text `"+N coins"`, and the amounts/reasons were already correct.
So the stale side is the test regex. No production change, no dual
format, no new convention.

## What changed

One file, `tests/test_world_prosperity.py` — `coin_payout_from`
only (+19/−1 lines, docstring included):

```python
settle_re = re.compile(r"^[^:\n]+: \+(\d+) 🪙 \((.*)\)$", re.MULTILINE)
```

- Matches the real settle line `{name}: +{coins} 🪙 ({why})` and
  **pins the 🪙 rendering as part of the contract**: a future
  production revert to plain `coins` fails loudly here with
  "no coin payout" instead of silently matching something else.
- Anchored per line (`^…$`, `re.MULTILINE`) so the novelty line
  (`🌱 Ada: novelty +50 🪙 (first win with build 'world' (+50))`) —
  which also carries `+N 🪙 (` — can never shadow the settle line:
  the settle line has nothing between the name's colon and the
  amount. The other look-alikes don't match either (quest line
  `🎯 … — +80 🪙` has no parenthesised reason; the final card uses
  styled digits, no `+`).
- The `\+` (positive-only) semantics and the `(coins, why)` return
  contract are unchanged.

Direct probe against live `quit` output (before the fix, old vs new
on the same messages): old regex → `None`; new helper →
`(265, 'town settled 40 + prosperity +175 + x1 normal + novelty 50')`
for the 360-day town and `(25, 'draw')` for the rps draw. The tests
themselves prove correct line selection: matching the novelty line
would yield coins=50 (fails `coins > 100`) and a why without
`"town settled"` (fails the new-town assertion).

Honest base note: the new regex pins behaviour that was already
correct at base — production is byte-identical (`git diff` shows only
this test file), so the new tests pass against base production code.
The old tests failed at base; the new tests pass at base because the
production behaviour they pin was never broken. No
fail-on-base/ pass-after production demonstration applies here, since
nothing production-side changed.

## Before / after numbers

`tests/test_world_prosperity.py` — 29 tests total:

- Before (base `702f7d8b`): **26 passed / 3 failed**
  - `WorldSettlementTests::test_quit_360_day_town_pays_prosperity`
  - `WorldSettlementTests::test_quit_new_town_pays_small_settlement`
  - `WorldSettlementTests::test_other_games_still_draw_on_quit`
- After: **29 passed / 0 failed** (exit 0). Failure count drops by
  exactly 3, zero new failures — verified by diffing the failure-name
  lists, not just counts.
- Reverse order (all 29 node IDs, reversed): **29 passed**, exit 0.

Neighbour 5-file set — 134 tests total
(`test_agency_adapters_proactive.py`, `test_agency_authority.py`,
`test_fix17_weaknesses.py`, `test_batchb_registry_identity.py`,
`test_layering.py`):

- Before: **130 passed / 4 failed** (matches slice-105 numbers)
  - `test_fix17_weaknesses.py::test_9_boomplay_search_live`
  - `test_fix17_weaknesses.py::test_16_layering_green`
  - `test_layering.py::TestLayering::test_dynamic_imports_are_frozen`
  - `test_layering.py::TestLayering::test_no_upward_imports`
- After: **130 passed / 4 failed** — identical failure-name list,
  zero change (as expected: the fix touches only the prosperity test
  file).

Note: pytest's `N passed, M failed in …s` summary line did not appear
in this cell's captured output (log ends at the FAILED list); counts
above are from `--collect-only` totals (29 / 134) plus the FAILED
lists and exit codes (0 / 1).

## Ruff

`tests/test_world_prosperity.py`: **3 errors before, 3 errors after**
— unchanged. The 3 are pre-existing and untouched by this slice
(e.g. `F841` unused `room` at line 437 in `test_old_save_migrates`,
`B007`); none is in the edited helper.

## Boot check

`python -m nomorals doctor` in an isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s106/nm-home-doctor`), worktree copy
verified (`nomorals.__file__` =
`/home/hatch/workspace/nomorals-2.0-gc-s106/nomorals/__init__.py`):

- **Exit 0**, first attempt (no retry needed), ~3.5 min.
- Printed the health report: `NoMorals Core 0.1.0 profile=workstation`,
  fresh DB (`schema v0, 0 tables, integrity ok`), disk ok,
  Python 3.12.3. No traceback, no errors.
- The report's `✗` entries (8 of them: php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb) are all
  "not provisioned on this machine yet — provisions on demand"
  items on a fresh isolated home, plus the scripted-mock LLM provider
  warning (no provider configured in the isolated home). None is a
  failure of this slice.
- Doctor is a health report, NOT a boot — it does not print
  "Devon: ready", and none is claimed here.

## Leftovers (not touched)

- `test_9_boomplay_search_live` — live site (still failing in the
  neighbour set).
- `test_16_layering_green` / 81 upward-import violations / 6 dynamic
  imports — still failing in the neighbour set.
- `tests/test_slots_quickstart.py` + `tests/test_wager_integrity.py`
  — same class of stale plain-text `coins` expectation as fixed here
  (they expect `"🪙 Ada: +500 coins (slots paid 2x on 500)"`, which
  no production code emits); failing at base, out of this slice's
  scope, but the same test-side re-pin would apply if a later slice
  takes them.
- Ruff's 3 pre-existing errors in `tests/test_world_prosperity.py`.
