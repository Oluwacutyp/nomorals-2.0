# CAPS SWEEP — Slice 56: the other six games stores out of the repo tree

Base: `df60ea0` (slice 55 head). Branch: `feat/games-classes-improve-slice56`.
Worktree: `~/workspace/nomorals-2.0-gc-s56`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = df60ea0).

## The leftover (slice 55, item 1)

> "Other games stores still default to the repo tree
> (`tournaments.py`, `invent.py`, `leagues.py`, `game_jam.py`,
> `gamemaster.py:quests`, `tournament_predictions.py`). No current
> test run leaves files there, and the one writing test
> self-cleans, so this is latent, not active pollution — but the
> same `NM_HOME` move (with legacy read fallback, as done here
> for ghosts) is still owed for those stores."

## Item 1 — Reproduce: all six stores live under the repo tree

**Verdict: reproduced for all six.** Probe
(`~/workspace/cap-sweep-scratch/s56/probe_pristine.py`, plain python,
pristine base — every resolution and every write lands in the repo):

| Store | Live path on pristine base | Write through real code path |
|---|---|---|
| tournaments | `nomorals/games/data/tournaments` | `new_tournament("Probe Cup", …)` → `t1797434842726.json` |
| invent | `nomorals/games/data/invented` | `save_design(…)` → `probe_game.json` |
| leagues | `nomorals/games/data/leagues` | `LeagueStore().save("probe-group", …)` → `probe-group.json` |
| game_jams | `nomorals/games/data/game_jams` | `JamStore().save_all("probe-group", …)` → `probe-group.json` |
| quests | `nomorals/games/data/quests` | `QuestBoard().post("probe-game", …)` → `probe-game.json` |
| tournament_predictions | `nomorals/games/data/tournament_predictions` | `save_book(…)` → `probe-t.json` |

`git status` after the probe showed all six dirs as untracked; probe
files removed afterwards, tree clean.

Note: the pollution is latent but not hypothetical — the engine's
tournament-finish path (`engine.py:3791`) calls
`tournament_predictions.book_for` → `load_book` → `prediction_dir()`,
which on pristine code `mkdir`s the repo-tree predictions dir on any
tournament finish even when no book exists. That is how an empty
`data/tournament_predictions/` dir appeared during this slice's own
test runs (see the flake note under Item 4).

## Item 2 — Fix: one shared resolver, six stores moved

**Verdict: all six moved, same pattern as slice 55's ghosts.**

New shared module `nomorals/games/store_home.py` (the resolution
idiom was already duplicated across `narration_learn` / `npc_learn` /
`tactics`; six more copies would have been worse):

1. **`$NM_<STORE>_DIR`** when set — explicit override.
2. **A per-process temp dir while running under pytest** (one
   `tempfile.mkdtemp` per store name, cached per process).
3. **`$NM_HOME/games/<store>` in production** — `core.paths.nm_path`.

The old repo-tree location is **read-only legacy**
(`legacy_store_dir()`): loads still read it when the live store has
no file for that item, and the first new record for the item migrates
it into the live store (live file written, legacy file unlinked).
Nothing is ever written there again. No test was changed to work
around a store.

Per-store changes (env knob registered in `core/config.py` `_ENV_MAP`
as `direct:<module>.py`, same as `NM_GHOSTS_DIR`):

| Store | Resolver | Env knob | Legacy fallback | Migration trigger |
|---|---|---|---|---|
| tournaments | `tournament_dir()` | `NM_TOURNAMENTS_DIR` | `load_tournament` (exact + short-id prefix glob), `list_tournaments` (live wins on id clash) | `Tournament.save()`; `delete_tournament` removes both copies |
| invent | `invention_dir()` | `NM_INVENTED_DIR` | `load_designs` (live wins on name clash) | `save_design()` |
| leagues | `_leagues_default_root()` / `leagues_root(context)` | `NM_LEAGUES_DIR` | `LeagueStore.load` | `LeagueStore.save()` |
| game_jams | `_jams_default_root()` / `jams_root(context)` | `NM_GAME_JAMS_DIR` | `JamStore.load_all` | `JamStore.save_all()` |
| quests | `_default_quests_dir()` / `QuestBoard(data_dir=None)` | `NM_QUESTS_DIR` | `QuestBoard._load` (a corrupt live file still wins over legacy, as before) | `QuestBoard._save()` |
| tournament_predictions | `prediction_dir()` | `NM_TOURNAMENT_PREDICTIONS_DIR` | `load_book` | `save_book()` |

`leagues_root` / `jams_root` keep their existing contract: the env
knob first, then the runtime context's `community_dir` when one is
carried (unchanged behaviour — the context override is a real
production mechanism), then the module default. The only behaviour
change is the module default itself: repo tree → pytest temp /
`$NM_HOME`. `QuestBoard` is only constructed with an explicit
`data_dir` in tests today and with the default nowhere in
production code — its default moved anyway, since it is the same
latent trap.

### Production-path proof (outside pytest, isolated NM_HOME)

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s56/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s56/nm_home_prod \
~/.venv-s10/bin/python ~/workspace/cap-sweep-scratch/s56/probe_prod.py
# 32/32 checks pass (log: probe run, exit 0)
```

Per store: live path is `$NM_HOME/games/<store>`; a write through
the real code path lands under `$NM_HOME`; the repo-tree dir is
untouched; a planted legacy file loads; the first new record
migrates it (live file holds old + new, legacy file gone, reload
still returns the data). `git status` clean afterwards.

## Item 3 — Committed test output in the six stores

**Verdict: none left to remove.** `git ls-files nomorals/games/data/`
lists only `words.txt` — slice 55 already removed the 6 "Test Cup"
tournament JSONs, and no other tracked file sits under any of the
six store dirs. No code or test references any file under them
(`tests/test_package_data_smoke.py` asserts
`nomorals/games/data/tournaments/t*.json` is absent, and it passes).

## Item 4 — Regression tests

**Verdict: added `tests/test_games_stores_home.py` (32 tests, 5–6 per
store: dir outside repo tree, write lands outside repo tree, env
override honoured, production default is `$NM_HOME`, legacy loads
and migrates — plus community-dir-still-wins for leagues/jams).**

- Pristine base: **30 failed, 2 passed** — the 2 passes are the
  `community_dir`-still-wins tests, which assert preserved behaviour
  and pass on pristine by design. The pristine run itself reproduced
  the pollution (all six data dirs created; removed afterwards).
- After the fix: **32 passed**.

One flake found and fixed in the tests themselves (not the product):
the first post-fix predictions run failed 3 tests with "save_book
recreated the repo-tree dir", then the identical command passed.
Cause: an *empty* `data/tournament_predictions/` dir pre-existed
from an earlier pristine-code run — pristine `prediction_dir()`
`mkdir`s the repo path on any load (the engine tournament-finish
path calls it), and an empty dir is invisible to `git status`, so
the run-1 tree looked clean while the dir existed. The tests
asserted the legacy *directory* did not exist; they now assert the
per-item legacy *file* does not exist, which is the actual invariant
("nothing is ever written there again"). Verified by re-running with
empty legacy dirs pre-created for `tournaments` and
`tournament_predictions`: exit 0.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest ... -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s56/tmp`. Logs in
`~/workspace/cap-sweep-scratch/s56/logs/`.

| Run | Collected | Baseline (df60ea0) | After fix |
|---|---|---|---|
| Batch A (sweep, slice40, spine) | 114 | 108 passed, 6 failed (all spine `policy.denied 'social.play'`) | not re-run separately (covered by full run) |
| Batch B (slice1/4/15/39/47, deadthings, economy_branch, quit_hygiene) | 337 | 336 passed, 1 failed (`test_gshop_new_items_refuse_without_arg`) | not re-run separately (covered by full run) |
| New regression file | 32 | **30 failed, 2 passed** | **32 passed** |
| Per-store after-runs | — | — | tournaments 106, invent 146, leagues 43, jams 43, quests 69, predictions 43 — all exit 0, `git status` clean apart from intended changes |
| Full affected set (16 files: new + ghosts + sweep + slice40 + spine + slice1/4/15/39/47 + deadthings + economy_branch + quit_hygiene + package_data_smoke + tools_games_failures + windows_pathproc) | 521 | — (see pristine row) | **512 passed, 8 failed, 1 skipped** |
| Same 14 files on pristine base (clean-checkout worktree, `git archive df60ea0`) | 484 | **475 passed, 8 failed, 1 skipped** | — |

Failure lists, full run vs pristine clean checkout — **same count
(8), one swap**:

- Both: 6 × `test_games_spine.py::TestGamesTool` (`policy.denied:
  actor … lacks 'social.play'`, pre-existing in this cell) +
  `test_games_economy_branch.py::test_gshop_new_items_refuse_without_arg`
  (pre-existing, also the batch B baseline failure).
- Pristine only: `test_games_slice47.py::UnoJustDrawnTests::test_drawn_playable_card_plays_at_once`
  (passes after the fix).
- After only: `test_games_slice15.py::EasyDeepeningTests::test_numberguess_hint_is_warm_cold_only`
  (passes on pristine; passes alone on the worktree — slice15 alone:
  76 passed, 0 failed).

Both are order-dependent flakes in game logic that touches no store
code (Uno just-drawn play, numberguess hint wording) — the same
flip-with-file-order pattern slice 55 documented for the trivia/Uno
skip tests. No regression from this change. Baseline failures are
all pre-existing and untouched.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s56/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s56/nm_home_boot \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log)
```

Honest result: exit code 0. Same shape as slice 55: a capability
inventory, 8 ✗ all "not provisioned on this machine yet —
provisions on demand" (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb). **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**
The isolated fresh home also warns that no LLM provider is
configured (scripted mock provider) and the database is schema v0
(96 pending, read-only). `git status` clean apart from intended
changes after the run.

## Files changed

- `nomorals/games/store_home.py` — new shared resolver
  (`resolve_store_dir`, `env_override`, `legacy_store_dir`,
  `_under_pytest`, per-store pytest temp cache).
- `nomorals/games/tournaments.py` — `tournament_dir()` resolution,
  `_legacy_tournament_dir()`, legacy fallback in `load_tournament` /
  `list_tournaments`, migration in `save()` / `delete_tournament`.
- `nomorals/games/invent.py` — `invention_dir()` resolution,
  `_legacy_invention_dir()`, merged `load_designs`, migration in
  `save_design()`.
- `nomorals/games/leagues.py` — `_leagues_default_root()` resolution,
  `_legacy_leagues_root()`, env-first `leagues_root()`, legacy
  fallback in `LeagueStore.load`, migration in `LeagueStore.save`.
- `nomorals/games/game_jam.py` — same shape as leagues for jams.
- `nomorals/games/gamemaster.py` — `_default_quests_dir()` /
  `_legacy_quests_dir()`, `QuestBoard` default, legacy fallback in
  `_load`, migration in `_save`.
- `nomorals/games/tournament_predictions.py` — `prediction_dir()`
  resolution, `_legacy_prediction_dir()`, legacy fallback in
  `load_book`, migration in `save_book()`.
- `nomorals/core/config.py` — `_ENV_MAP` gains `NM_TOURNAMENTS_DIR`,
  `NM_INVENTED_DIR`, `NM_LEAGUES_DIR`, `NM_GAME_JAMS_DIR`,
  `NM_QUESTS_DIR`, `NM_TOURNAMENT_PREDICTIONS_DIR` (all verified to
  resolve to real files).
- `tests/test_games_stores_home.py` — new regression tests (32).

## Leftovers

1. **Live verification still owed on the user's box**: real
   tournaments/leagues/jams/quests/designs/books from before the
   move live under the repo tree there and should load from the
   legacy path until their first new record migrates them; new
   records should land under `$NM_HOME/games/<store>`.
2. **Pre-existing flaky tests** (order-dependent, untouched here):
   `test_numberguess_hint_is_warm_cold_only` (slice15) and
   `test_drawn_playable_card_plays_at_once` (slice47 Uno) flip
   pass/fail with file order in combined runs — the same pattern
   slice 55 noted for the trivia/Uno skip tests. Needs a
   determinism fix, not a store fix.
3. **Baseline failures (8 in the combined run, all pre-existing,
   untouched)**: 6 spine `policy.denied 'social.play'`, gshop
   `test_gshop_new_items_refuse_without_arg`, plus the flaky swap
   above.
4. The seasons store (`tournaments_seasons.py`) still defaults to
   `~/.devon/community/seasons` — outside this slice's six stores,
   and a different home convention, so it was left alone.
