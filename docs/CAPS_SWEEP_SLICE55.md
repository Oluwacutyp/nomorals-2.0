# CAPS SWEEP — Slice 55: games ghost-run JSON test pollution

Base: `833253f` (slice 54 head). Branch: `feat/games-classes-improve-slice55`.
Worktree: `~/workspace/nomorals-2.0-gc-s55`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = 833253f).

## The leftover (from slice 48)

> "Running the games tests writes ghost-run JSON into
> `nomorals/games/data/ghosts/` in the worktree (test pollution, not
> part of this slice); removed before committing. A test run that
> writes into the repo tree rather than a tmp dir is itself a
> leftover worth a look."
> — `docs/CAPS_SWEEP_SLICE48.md`

## Item 1 — Reproduce: which tests pollute, and through which code path

**Verdict: reproduced. 11 test files write 19 distinct ghost-run JSON
files into the repo tree on the pristine base.**

### Code path (the cause)

`GameEngine._finish_inner` (`nomorals/games/engine.py:3715`) records
one `GhostRun` per human with a score > 0 on every finished game,
via `nomorals/games/ghosts.py:record_ghost_run`. `ghost_dir()` was:

```python
def ghost_dir() -> _Path:
    p = _Path(__file__).resolve().parent / "data" / "ghosts"
    p.mkdir(parents=True, exist_ok=True)
    return p
```

A hardcoded path under the repo tree — no env knob, no `NM_HOME`,
no pytest guard. Any test that plays a real game to a finish with a
human score > 0 writes there. (`nomorals/games/data/` is explicitly
un-ignored in `.gitignore` line 51, `!nomorals/games/data/`, so the
files show up in `git status` — the pollution is visible, not hidden.)

### Reproduce commands (all on pristine base 833253f)

```sh
cd ~/workspace/nomorals-2.0-gc-s55
export TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp
~/.venv-s10/bin/python -m pytest <games test files> -q -p no:cacheprovider
git status --porcelain   # shows ?? nomorals/games/data/ghosts/
```

Batches run (full games set, 5 batches, logs in
`~/workspace/cap-sweep-scratch/s55/logs/`):

| Batch | Files | Collected | Baseline failures | Ghost files written |
|---|---|---|---|---|
| 1 | settle, engine_pass, slice5, sweep | 135 | 0 | none |
| 2 | slice1/4/15/39/40/41/47, deadthings, economy_branch, quit_hygiene, gear_failures, math | 462 | 1 | none |
| 3 | lifecycle, seasons, seasons_failures, matchmaking, matchmaking_failures, room_closes, puzzles, sudoku, mastery, ai | 177 | 4 | anagram, cryptogram, sudoku, ttt |
| 4 | achievements_failures, dm, economy_failures, f2, fairness, film_failures, g1, games_ambitious_failures, games_base_failures, gifting_failures, godtier, hardening, house_winner, intellect, matchmaking_failures, organs_wiring, pass17, players_failures, relay_failures, room_closes, seasons_failures, titles_failures, trivia_forge_failures, wave86, whatsapp_format_failures | 427 | 30 | 20q, blackjack, checkers, digits, dueltest, gomoku, hangman, poker, reversi, roulette, rps, world, wyrr |
| 5 | game_action_menu, game_boards, game_buttons, game_economy_rewards, game_end_buttons, game_identity_username, game_move_routing, game_ux, case_game, craft_webgames_standalone, math_game, npc_gamemaster, step10_game, tools_games_failures, wave85_games | 318 | 1 | arena, case |

Per-file attribution (each file run alone on the pristine base, ghosts
dir removed between runs; logs `attr_<file>.log`):

| Test file | Ghost files written |
|---|---|
| `tests/test_games_puzzles.py` | anagram.json, cryptogram.json |
| `tests/test_games_sudoku.py` | sudoku.json |
| `tests/test_games_mastery.py` | ttt.json |
| `tests/test_games_f2.py` | 20q, blackjack\*, checkers, gomoku, reversi, world |
| `tests/test_games_fairness.py` | roulette\* |
| `tests/test_games_wave86.py` | 20q, digits, hangman, poker, rps |
| `tests/test_games_house_winner.py` | 20q, rps, wyrr |
| `tests/test_games_hardening.py` | dueltest |
| `tests/test_case_game.py` | case.json |
| `tests/test_game_end_buttons.py` | arena.json |
| `tests/test_game_ux.py` | arena.json |

\* Order-dependent: `blackjack.json` appears when `test_games_f2.py`
runs alone but not in the 4A group run; `roulette.json` appears when
`test_games_fairness.py` runs alone but not in the 4A group run.
Which ghost file a run writes depends on which finishes actually
complete (house turns / RNG), so the exact set varies run to run —
the mechanism, not the file list, is the stable fact. The full
19-file set was confirmed by running the polluting files together
against a clean checkout of the base (`git archive 833253f`, log
`baseline_polluters.log`): 18 files written (all but blackjack).

Example ghost file content (test output, player "Ada", recorded by
the engine finish):

```json
[{"player": "Ada", "build": "anagram", "score": 680,
  "duration_s": 0.118, "moves": [], "recorded_at": 1797430747.88}]
```

No ghost file is a legitimate committed fixture: none of the 19
names is referenced by any test or production code, and the ghosts
dir does not exist at base — every file in it is test output.
(`nomorals/games/data/words.txt` is the only real fixture in that
tree and was left alone.)

## Item 2 — Fix the cause in production code

**Verdict: fixed in `nomorals/games/ghosts.py` (production code, not
the tests). No test was changed to work around the store.**

Resolution order in `ghost_dir()`, following the established games
pattern (`NM_NARRATION_LEARN_DIR` / `NM_NPC_LEARN_DIR` in
`narration_learn.py` / `npc_learn.py`):

1. **`$NM_GHOSTS_DIR`** when set — explicit override (registered in
   `nomorals/core/config.py` `_ENV_MAP` as
   `"NM_GHOSTS_DIR": "direct:nomorals/games/ghosts.py"`, alongside
   the other `NM_*_DIR` knobs).
2. **A per-process temp dir while running under pytest**
   (`PYTEST_CURRENT_TEST` set or `pytest` imported; one
   `tempfile.mkdtemp(prefix="nm-ghosts-test-")` cached per process
   so a record and a later load in the same run see the same dir).
   This is what makes the invariant hold without touching any of
   the 11 polluting test files.
3. **`$NM_HOME/games/ghosts` in production** — the data-home
   convention (`nomorals.core.paths.nm_path`), the same convention
   the narration/NPC learn stores use. The repo tree is never a
   production default.

The old repo-tree location is **read-only legacy**: `load_ghost_runs`
reads it when the live store has no file for that game, so recorded
runs from before the move keep ranking, and the first new record for
a game migrates the legacy population into the live store
(`record_ghost_run` loads through the fallback, writes only to the
live store). Nothing is ever written there again. `GHOST_MAX_RUNS`
is unchanged (already `None` = unlimited by default).

### Production-path proof (outside pytest, isolated NM_HOME)

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s55/nm_home_prod \
~/.venv-s10/bin/python ~/workspace/cap-sweep-scratch/s55/probe_prod.py
# ghost_dir() = .../nm_home_prod/games/ghosts
# loaded: [('Probe', 5)]
# file: nm_home_prod/games/ghosts/probe-game.json; repo tree ghosts dir absent
```

### Legacy-migration proof (same setup, legacy file planted in the repo tree, removed afterwards)

```sh
# legacy load: [('Old', 99)]  →  after record: [('Old', 99), ('New', 7)]
# migrated file appears under $NM_HOME/games/ghosts/legacy-game.json
# legacy repo file untouched; probe dir removed, git status clean after
```

## Item 3 — Sweep the same shape one step further

**Verdict: ghosts were the only persisting tree-writer in the games
area. Same-shape defaults found, none polluting; one piece of already
committed pollution removed.**

Grepped all `Path(__file__).parent / "data"` writers in
`nomorals/games/`: `ghosts.py` (fixed here), `tournaments.py`
(`data/tournaments`), `invent.py` (`data/invented`), `leagues.py`
(`data/leagues`), `game_jam.py` (`data/game_jams`),
`gamemaster.py` (`data/quests`), `tournament_predictions.py`
(`data/tournament_predictions`). Across batches 1–5 on the pristine
base, **no test run created any file under those dirs** — the only
files present were the 6 already-tracked tournament JSONs below.
The one test that writes tournaments,
`test_games_sweep.py::test_new_tournament_format`, deletes its file
in a `finally` ("don't pollute the tournaments data dir") and is
self-cleaning. Those other stores keep their repo-tree defaults in
this slice — moving all of them to `NM_HOME` is a bigger production
behaviour change than this slice's focus; recorded as a leftover.

**Committed pollution removed:** 6 tournament JSONs tracked at base
under `nomorals/games/data/tournaments/`, committed in `e6a9545`,
were test output, not fixtures — contents are "Test Cup" with
players `a`/`b`/`c` and timestamp ids (`t1791571515461` etc.), and no
test or production code references them by id or by "Test Cup".
Removed with `git rm` (staged deletions in this commit). Verified
after removal: `test_games_sweep.py` passes in full and no new
tournament file appears.

## Item 4 — Regression test

**Verdict: added `tests/test_games_ghosts_home.py` (5 tests). 5/5 fail
on pristine code, 5/5 pass on the fix.**

- `test_ghost_dir_is_outside_repo_tree` — `ghost_dir()` is not the
  legacy repo path and not under the repo root.
- `test_engine_finish_writes_nothing_under_repo_tree` — plays a full
  easy anagram match as Ada through the real engine (the exact path
  that wrote `anagram.json`); asserts the run was recorded AND the
  repo-tree ghosts dir does not exist afterwards.
- `test_nm_ghosts_dir_override_is_honoured` — `NM_GHOSTS_DIR`
  round-trip (record + load) lands in the override dir.
- `test_production_default_is_nm_home` — with pytest detection
  patched off and `NM_HOME` set, `ghost_dir()` is
  `$NM_HOME/games/ghosts`.
- `test_legacy_runs_still_rank` — legacy file (via patched
  `_legacy_ghost_dir`) still loads, and recording migrates it into
  the live store.

Pristine run (before the fix):

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp \
~/.venv-s10/bin/python -m pytest tests/test_games_ghosts_home.py -q
# 5 failed; git status showed ?? nomorals/games/data/ghosts/
# (the test itself reproduced the pollution; dir removed after)
```

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest ... -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp`. Logs in
`~/workspace/cap-sweep-scratch/s55/logs/`.

| Run | Collected | Baseline (833253f) | After fix |
|---|---|---|---|
| Batch 1 (settle, engine_pass, slice5, sweep) | 135 | 135 passed, 0 failed | not re-run (no pollution, untouched paths) |
| Batch 2 (slice1/4/15/39/40/41/47, deadthings, economy_branch, quit_hygiene, gear_failures, math) | 462 | 461 passed, 1 failed (`test_gshop_new_items_refuse_without_arg`) | re-run in two parts (polluter run + slice40/41/gear_failures/math): same 1 failure, `git status` clean, no ghosts dir |
| Batch 3 (lifecycle, seasons, seasons_failures, matchmaking, matchmaking_failures, room_closes, puzzles, sudoku, mastery, ai) | 177 | 173 passed, 4 failed | re-run with batch 5: same 4 failures, `git status` clean, no ghosts dir |
| Batch 4 (25 files) | 427 | 397 passed, 30 failed | **397 passed, 30 failed — identical failure list**, `git status` clean, no ghosts dir |
| Batch 5 (15 files) | 318 | 317 passed, 1 failed (`test_game_registry_has_all_twenty_two`) | re-run with batch 3: same 1 failure, `git status` clean, no ghosts dir |
| Polluter combined (19 files, pristine copy vs worktree) | 571 | 559 passed, 12 failed | 559 passed, 12 failed — same count, one swap (see below) |
| New regression file | 5 | **5 failed** | **5 passed** |

Baseline failures are all pre-existing and unrelated to ghosts
(store/ledger cap tests ×20 across the `*_failures` files, f2 ×4,
house_winner ×3, hardening mafia, gifting, room_closes, sudoku,
mastery, ai howto, wave85 registry, economy_branch gshop). None was
fixed or touched in this slice.

One swap in the polluter-combined run: baseline failed
`test_games_slice39.py::UnoRulesTests::test_skip_jumps_a_seat` and
passed `test_games_slice1.py::MoveButtonTests::test_trivia_skip_is_a_real_move`;
after the fix the two flipped. Both are order-dependent skip tests
whose house takes its own turn after the skip (trivia: the house
loses a life on its turn, `{'ai:trivia:0': 2} != 3`) — ghost storage
never touches lives or turn order. The trivia test failed again in
a later sweep+slice1 run and passes alone, confirming it is a
pre-existing flake that flips with file order, not a regression
from this change. Left as a leftover (not fixed here).

After the fix, **every games test run leaves `git status` clean**
(apart from the intended changes of this slice itself): the
polluter-combined run, batch 3+5 re-run, and batch 4 re-run all
show only `M nomorals/core/config.py`, `M nomorals/games/ghosts.py`,
`?? tests/test_games_ghosts_home.py` (plus the staged tournament
deletions), and `nomorals/games/data/ghosts/` is never created.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s55/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s55/nm_home_boot \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log, 80 lines)
```

Honest result: exit code 0. The report is a capability inventory
(14 ✓ / 8 ✗); the 8 ✗ are all "not provisioned on this machine yet
— provisions on demand" (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb). **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**
The isolated fresh home also warns that no LLM provider is
configured, so Devon runs on the scripted mock provider there
(expected in a fresh home with no `.env`).

## Files changed

- `nomorals/games/ghosts.py` — `ghost_dir()` resolution
  (`NM_GHOSTS_DIR` → pytest temp dir → `$NM_HOME/games/ghosts`),
  `_legacy_ghost_dir()` read-only legacy, `_load_from()` with
  legacy fallback, `load_ghost_runs()` fallback, doc updates.
- `nomorals/core/config.py` — `_ENV_MAP` gains
  `"NM_GHOSTS_DIR": "direct:nomorals/games/ghosts.py"`.
- `tests/test_games_ghosts_home.py` — new regression tests (5).
- `nomorals/games/data/tournaments/t17915*.json` (6 files) — removed;
  committed test output, unreferenced.

## Leftovers

1. **Other games stores still default to the repo tree**
   (`tournaments.py`, `invent.py`, `leagues.py`, `game_jam.py`,
   `gamemaster.py:quests`, `tournament_predictions.py`). No current
   test run leaves files there, and the one writing test
   self-cleans, so this is latent, not active pollution — but the
   same `NM_HOME` move (with legacy read fallback, as done here
   for ghosts) is still owed for those stores.
2. **Pre-existing flaky skip tests**: `test_trivia_skip_is_a_real_move`
   (slice1) and `test_skip_jumps_a_seat` (slice39 Uno) flip
   pass/fail with file order — the house's own turn after a skip
   changes state the test asserts on. Not caused by this slice;
   needs a determinism fix (seeded house / assert only the
   skipping player's state).
3. **Baseline failures (35 unique, all pre-existing, untouched)**:
   the 20 store/ledger cap tests across `test_games_achievements_failures`,
   `test_games_games_ambitious_failures`, `test_games_players_failures`,
   `test_games_trivia_forge_failures`, `test_games_whatsapp_format_failures`
   (4 each), f2 ×4, house_winner ×3, plus hardening mafia, gifting
   set_status, room_closes cycle, sudoku solve, mastery 2048,
   ai group howto, wave85 registry (22 games), economy_branch gshop.
4. Live verification still owed on the user's box: ghost runs from
   real play should land under `$NM_HOME/games/ghosts` on their
   machine (the move means old runs under the repo tree are read
   from the legacy path until their first new record migrates them).
