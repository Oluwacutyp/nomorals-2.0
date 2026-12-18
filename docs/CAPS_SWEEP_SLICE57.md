# CAPS SWEEP — Slice 57: the seasons store out of `~/.devon`

Base: `2c52504` (slice 56 head). Branch: `feat/games-classes-improve-slice57`.
Worktree: `~/workspace/nomorals-2.0-gc-s57`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = 2c52504).

## The leftover (slice 56, item 4)

> "The seasons store (`tournaments_seasons.py`) still defaults to
> `~/.devon/community/seasons` — outside this slice's six stores,
> and a different home convention, so it was left alone."

## Item 1 — Reproduce: where the seasons store actually lives

**Verdict: reproduced — and the answer is (a), with a twist.**
Probe (`~/workspace/cap-sweep-scratch/s57/probe_pristine.py`, plain
python, pristine base, faked HOME so the real `~/.devon` is never
touched — every resolution and every write lands in the fake home):

| Check | Result on pristine base |
|---|---|
| `seasons_root()` | `~/.devon/community/seasons` — ignores `NM_HOME` entirely, no env knob |
| `seasons_root(ctx)` with `community_dir` | `<community_dir>/seasons` (the override works) |
| `SeasonStore().root` | `~/.devon/community/seasons` (ctor ignores context entirely) |
| `record_season_results(...)` (no context) | writes `~/.devon/community/seasons/s57-probe-group.json`; nothing under `$NM_HOME` |
| `AsyncGameStore().root` (same module) | `~/.devon/community/async_games`; save lands there too |
| `NM_SEASONS_DIR` / `NM_ASYNC_GAMES_DIR` | do not exist |

So `~/.devon/community/seasons` **is** the genuine production home
today — not a stray second home for seasons. Evidence:

* It is the community family's home, shared by ~20 stores
  (`orchestration`, `group_economy`, `events`, `parties`,
  `liveliness`, `daily_quiz`, … all `Path.home() / ".devon" /
  "community" / <store>`).
* The store is *defined* as the community dir's `seasons` folder:
  `seasons_root(context)` returns `<community_dir>/seasons` when the
  runtime carries one — the same resolution the community
  orchestration uses. That override is a real production mechanism.
* `community_dir` is **never assigned anywhere in production code**
  (only read via `getattr`, set in tests) — so in production the
  `~/.devon` default always applies.

The twist: it is still a *divergent* home convention from `$NM_HOME`
(default `~/.nomorals`). It ignores `NM_HOME`, has no env knob, and
has **no pytest isolation** — a bare `SeasonStore()` / `AsyncGameStore()`
`mkdir`s and writes into the real user home. That last point is not
latent: the real `~/.devon/community/seasons/` in this cell already
held ~100 files (group ids `telegram:*`, `relay:*`, `test:*`,
`local:*`, `tg:*`, dated Dec 12–16) written there by earlier test
runs. So the store needs the same env-knob + pytest-temp treatment
as slice 56's six — re-rooted, not left alone.

**Production-home decision: `$NM_HOME/community/seasons`, not
`$NM_HOME/games/seasons`.** The store is the community dir's
`seasons` folder by definition, its tick touches sibling community
stores (`GroupEconomy`), and the community family stays together
under one re-rooted home. The `community_dir` override is preserved
unchanged (env knob first, then context, then the module default —
the same order slice 56 kept for leagues/jams).

## Item 2 — Fix: seasons + async sibling onto the shared pattern

**Verdict: both stores moved.** The async-game store lives in the
same module, shares the identical default-root code, and has the
identical defect (same `~/.devon/community/*` default, same
unprotected load+save migration path — see the incident below). It
moves in the same change; leaving it would leave the module's
`~/.devon` default in place. Both knobs are registered in
`core/config.py` `_ENV_MAP` as `direct:nomorals/games/tournaments_seasons.py`.

| Store | Resolver | Env knob | Production default | Legacy (read-only) |
|---|---|---|---|---|
| seasons | `seasons_root()` / `_seasons_default_root()` | `NM_SEASONS_DIR` | `$NM_HOME/community/seasons` | `~/.devon/community/seasons` |
| async games | `async_store()` / `_async_root()` | `NM_ASYNC_GAMES_DIR` | `$NM_HOME/community/async_games` | `~/.devon/community/async_games` |

`nomorals/games/store_home.py` gains a `family` parameter on
`resolve_store_dir` (`"games"` default, `"community"` for these two
— production home `$NM_HOME/<family>/<subdir>`); the six slice-56
callers are untouched. Per-store shape, exactly like slice 56:

* env knob → per-process pytest temp dir → `$NM_HOME/community/<store>`;
  `community_dir` from the runtime context still wins over the
  module default (after the env knob), unchanged behaviour.
* `SeasonStore.load` / `AsyncGameStore.load_all`: live first, legacy
  second (a corrupt live file still wins over legacy, as before).
* `SeasonStore.save` / `AsyncGameStore.save`: first new record
  migrates the item into the live store (live file written, legacy
  file unlinked). `SeasonStore.group_ids()` unions live + legacy
  (live wins on id clash), so the season tick sees legacy groups
  too — in production the first tick after the move migrates them
  all into the live store, which is the intended migration.

### The pytest guard — and the data loss that forced it

**The first combined after-fix run deleted the real-home legacy
data.** `~/.devon/community/seasons/` went from ~100 files to 0
(`async_games/` is 0 files now too; its prior contents were never
inventoried, so only the mechanism, not a count, is claimed for it).
Mechanism: the tick iterates `group_ids()` (now unioned with legacy)
and saves every group unconditionally, and `load()` falls back to
legacy while `save()` unlinks it — so with a temp root, a legacy
group is "migrated" into a `TemporaryDirectory` that `tearDown`
deletes. The same hazard applies to any load+save with a group id
that exists in the real home (`telegram:g1` is used by real tests).
That run also failed `SeasonTickTests::test_tick_closes_season_and_pays_prizes`
(the tick closed legacy groups' stale seasons and paid their prizes
through the test's injected ledger, breaking the expected payout list).

What was lost: this cell's accumulated test-scratch season/async
data (group ids `telegram:*`, `relay:*`, `test:*`, …), **not** the
user's live production data — Devon runs on the user's Windows box,
and this VM's `~/.devon` holds test-run artifacts. It is not
recoverable: the migrated copies went into `TemporaryDirectory`
roots that were cleaned, and a filesystem search
(`~/workspace`, `~/.devon`, `/tmp`) found no surviving copies.

The fix for the fix: `_legacy_seasons_enabled()` /
`_legacy_async_enabled()`. Under pytest the **real** home is
off-limits — the legacy location is consulted (load fallback, save
unlink, `group_ids` union) only when the legacy root has been
explicitly patched to a test-controlled dir (the migration tests);
in production (not under pytest) the real legacy is always
consulted. This is the one place slice 56's pattern needed
extending: its six stores' legacy lived in the (empty) repo tree,
so a test run could never meet real data there; the seasons legacy
lives in the populated real home, so the pattern as-is was
destructive. The guard is pinned by a test in each class
(`test_real_devon_home_is_never_consulted_under_pytest`).

Guard proof: sacrificial files planted in the **real** home
(`telegram:g1.json` in both legacy dirs, sha256 recorded — the exact
group id the organs-wiring test plays), full combined set re-run,
both files survived byte-identical (`sha256sum -c` OK); planted
files then removed, leaving both dirs empty as found after the
incident.

### Production-path proof (outside pytest, isolated NM_HOME)

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s57/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s57/nm_home_prod \
~/.venv-s10/bin/python ~/workspace/cap-sweep-scratch/s57/probe_post.py
# 15/15 checks pass (log: probe run, exit 0)
```

Per store: live path is `$NM_HOME/community/<store>`; a write
through the real code path lands under `$NM_HOME`; the env override
wins; `community_dir` still wins; a planted legacy file loads; the
first new record migrates it (live file holds old + new, legacy file
gone, reload still returns the data). Repo tree untouched.
Re-run after the guard: still 15/15 — the guard does not affect
production (not under pytest → legacy always enabled).

## Item 3 — Any other store still outside the pattern?

**Verdict: one left — `daily_quiz`, listed as a leftover, not fixed
here.** Inventory after this slice (games area):

| Location | Status |
|---|---|
| `games/data/*` (`Path(__file__).parent / "data"`) | only `lexicon.py:24` (`words.txt`, a read-only data file, not a store), `ghosts.py:161` (`_legacy_ghost_dir`, the slice-55 read-only legacy), and `store_home.py:84` (`legacy_store_dir`, the helper itself). No live store left. `git ls-files nomorals/games/data/` lists only `words.txt`. |
| `~/.devon` defaults in games | `tournaments_seasons.py` — fixed this slice. **`daily_quiz.py:82`** — `_quiz_default_root()` still returns `~/.devon/community/daily_quiz`, same defect class (no env knob, no pytest isolation, `quiz_root()` mirrors `seasons_root()` including the `community_dir` override). Consumed by `agents/partner/runtime_games.py:769` (`DailyQuizStore(quiz_root(context))`). Left for a follow-up slice. |
| `~/.devon` defaults elsewhere (37 hits repo-wide) | out of scope for this slice (community family, media, location, … — a whole-home migration, not one store). |

## Item 4 — Regression tests

**Verdict: added 14 tests to `tests/test_games_stores_home.py`
(`SeasonHomeTests` + `AsyncGameHomeTests`, 7 each: dir outside the
old `~/.devon` home, write lands outside it, env override honoured,
production default is `$NM_HOME/community/<store>`, `community_dir`
still wins, legacy loads and migrates, real home never consulted
under pytest).**

- Pristine base (product code at `2c52504`, new tests in tree):
  **10 failed, 2 passed** out of the first 12 — the 2 passes are the
  `community_dir`-still-wins tests, which assert preserved behaviour
  and pass on pristine by design. The 2 guard tests were added after
  the pristine run; on pristine they error (the `_legacy_*_enabled`
  helpers do not exist), which is the same "requires the fix"
  outcome. The pristine run itself wrote one probe file into the
  real home (`s57-probe-group.json`); the test's `addCleanup`
  removed it.
- After the fix: **46 passed** in the file (32 slice-56 + 14 new),
  exit 0, `git status` clean apart from intended changes, no `s57*`
  files in the real home.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest ... -q -p no:cacheprovider`,
`TMPDIR=~/workspace/cap-sweep-scratch/s57/tmp`. Logs in
`~/workspace/cap-sweep-scratch/s57/logs/`. (This pytest prints no
summary line under `-q` here; counts below are counted from the
progress dots/`F`s in the logs.)

| Run | Collected | Baseline (2c52504) | After fix |
|---|---|---|---|
| New regression file | 46 (32 old + 14 new) | 12 new: **10 failed, 2 passed** (32 old: all pass — not re-run separately on pristine) | **46 passed** |
| Affected set (7 files: new + organs_wiring + slice41 + group_games + deadthings + economy_branch + quit_hygiene) | 263 → 265 (guard tests) | **251 passed, 12 failed** | run 1 (pre-guard): 260 passed, 3 failed; run 2 (with guard): **263 passed, 2 failed** |
| Production probe | 15 | n/a (probe is post-fix only) | **15/15** |

Failure lists:

- Baseline (12): 10 new seasons/async tests + `QuizJobTests::test_ensure_daily_quiz_job_idempotent` + `test_gshop_new_items_refuse_without_arg`.
- After run 1 (3): `SeasonTickTests::test_tick_closes_season_and_pays_prizes` (**my bug** — the tick paid legacy groups' prizes; fixed by the guard, passes alone and in run 2), QuizJob, gshop.
- After run 2 (2): QuizJob + gshop only — both also in the baseline.
  - QuizJob fails **alone** on the fixed code too (`ensure_daily_quiz_job` returns `'created'` on the second call instead of `'unchanged'`): deterministic, pre-existing, in `daily_quiz` — untouched by this slice. It is the same class of pre-existing failure slice 56 documented.
  - gshop `test_gshop_new_items_refuse_without_arg` is the known pre-existing baseline failure from slice 56.

No other test was touched. `git status` after every run: only the
four intended files.

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s57/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s57/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s57/probe_home \
~/.venv-s10/bin/python -m nomorals doctor
# exit 0 (log: logs/doctor.log)
```

Honest result: exit code 0. Same shape as slice 56: a capability
inventory, 8 ✗ all "not provisioned on this machine yet —
provisions on demand" (php-web, temurin-jdk, ghidra-headless,
unblob, binwalk, tshark, frida, gdb). **"Devon: ready" does NOT
appear — `doctor` does not print that line, so it is not claimed.**

## Files changed

- `nomorals/games/store_home.py` — `resolve_store_dir` gains
  `family="games"|"community"` (`$NM_HOME/<family>/<subdir>`).
- `nomorals/games/tournaments_seasons.py` — seasons + async moved
  onto the shared pattern (`NM_SEASONS_DIR` /
  `NM_ASYNC_GAMES_DIR` → pytest temp → `$NM_HOME/community/<store>`,
  `community_dir` still wins); legacy fallback + migrate-on-first-save
  in `SeasonStore` / `AsyncGameStore`; `group_ids()` unions legacy;
  `_legacy_*_enabled()` pytest guard on every legacy consult site.
- `nomorals/core/config.py` — `_ENV_MAP` gains `NM_SEASONS_DIR`
  and `NM_ASYNC_GAMES_DIR` (`direct:nomorals/games/tournaments_seasons.py`,
  both verified to resolve to the real file).
- `tests/test_games_stores_home.py` — 14 new tests (7 seasons, 7 async).

## Leftovers

1. **The data loss above**: this cell's `~/.devon/community/seasons/`
   (~100 test-scratch files) and `async_games/` (contents
   uninventoried) were emptied by the first after-fix combined run,
   before the guard existed. Not recoverable from this cell. It was
   test-scratch data, not the user's live data — but the same code
   path on the user's box would have migrated their real legacy
   seasons into `$NM_HOME/community/seasons` on the first tick,
   which is the intended production behaviour, not a loss. The
   guard exists so test runs can never do it again.
2. **Live verification still owed on the user's box**: real seasons
   from before the move live under `~/.devon/community/seasons`
   there and should load from the legacy path until their first new
   record (or the first season tick) migrates them; new records
   should land under `$NM_HOME/community/seasons`. Same for async
   games under `~/.devon/community/async_games`.
3. **`daily_quiz` is the last games store outside the pattern**
   (`daily_quiz.py:82`, `~/.devon/community/daily_quiz`, no env knob,
   no pytest isolation). Same move owed; it was not in this slice's
   scope.
4. **Pre-existing failures (2 in the combined run, untouched)**:
   `QuizJobTests::test_ensure_daily_quiz_job_idempotent` (fails
   alone; `daily_quiz` job idempotency) and
   `test_gshop_new_items_refuse_without_arg` (slice-56 baseline).
5. **The wider `~/.devon` family** (37 `Path.home() / ".devon"`
   hits repo-wide: community stores, media, location, …) still
   ignores `NM_HOME` — a whole-home migration, not one store.
