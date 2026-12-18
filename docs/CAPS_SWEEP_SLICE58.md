# CAPS SWEEP — Slice 58: the daily_quiz store out of `~/.devon`

Base: `62fe3ca` (slice 57 head). Branch: `feat/games-classes-improve-slice58`.
Worktree: `~/workspace/nomorals-2.0-gc-s58`. Verified clean at start
(`git status --porcelain` empty, `git log --oneline -1` = 62fe3ca).

## The leftover (slice 57, item 3)

> "`daily_quiz` is the last games store outside the pattern
> (`daily_quiz.py:82`, `~/.devon/community/daily_quiz`, no env knob,
> no pytest isolation). Same move owed; it was not in this slice's
> scope."

## Safety note — the slice-57 data loss, not repeated here

Slice 57's first combined after-fix run deleted the real-home legacy
data (`~/.devon/community/seasons/` went from ~100 files to 0) because
a legacy-migration path ran under pytest against the real home. This
slice built the pytest guard **first** (before any combined run against
the new code): `_legacy_quiz_enabled()` in `daily_quiz.py`, the exact
twin of slice 57's `_legacy_seasons_enabled()` / `_legacy_async_enabled()`.

Guard proof: sacrificial files planted in the **real** home
(`telegram:g1.json` and `s58-marker.json` in
`~/.devon/community/daily_quiz/`, sha256 recorded in
`~/workspace/cap-sweep-scratch/s58/logs/markers-before.sha256` — the
real `daily_quiz` legacy dir was empty before this slice, so these
two files were the only contents). They survived byte-identical
(`sha256sum -c` OK) through the baseline run, the post-fix stores
run, the pristine new-tests run, the post-fix production probe, and
the full after-fix combined run, and were then removed, leaving the
dir empty as found. The new test
`test_real_home_marker_survives_a_store_run` pins the guard in the
suite (it plants its own marker and removes it, so it needs no
pre-existing state).

## Item 1 — Reproduce: where the daily_quiz store actually lives

**Verdict: reproduced.** Probe
(`~/workspace/cap-sweep-scratch/s58/probe_pristine.py`, plain python,
pristine base, faked HOME so the real `~/.devon` is never touched):

| Check | Result on pristine base |
|---|---|
| `quiz_root()` | `~/.devon/community/daily_quiz` — ignores `NM_HOME` entirely, no env knob |
| `quiz_root(ctx)` with `community_dir` | `<community_dir>/daily_quiz` (the override works) |
| `DailyQuizStore().root` | `~/.devon/community/daily_quiz` (ctor ignores context entirely) |
| `store.save("telegram:g1", …)` (no context) | writes `~/.devon/community/daily_quiz/telegram:g1.json`; nothing under `$NM_HOME` |
| `NM_DAILY_QUIZ_DIR` | does not exist — `quiz_root()` ignores it |

So `~/.devon/community/daily_quiz` **is** the genuine production home
today — the community family's home, consumed by
`agents/partner/runtime_games.py:769`
(`DailyQuizStore(quiz_root(self.context))`) and by the tick
(`run_daily_quiz_tick_once` → `quiz_root(context)`). It is still a
divergent home convention from `$NM_HOME` (default `~/.nomorals`):
it ignores `NM_HOME`, has no env knob, and has **no pytest isolation**
— a bare `DailyQuizStore()` mkdirs and writes into the real user home.

**Production-home decision: `$NM_HOME/community/daily_quiz`, not
`$NM_HOME/games/daily_quiz`.** The store is the community dir's
`daily_quiz` folder by definition, its close folds into the season
board (a sibling community store), and the community family stays
together under one re-rooted home — the same call slice 57 made for
seasons. The `community_dir` override is preserved unchanged (env
knob first, then context, then the module default — the same order
slice 57 kept).

## Item 2 — Fix: daily_quiz onto the shared pattern

**Verdict: moved.** One store, one module, the slice-57 shape exactly:

| Store | Resolver | Env knob | Production default | Legacy (read-only) |
|---|---|---|---|---|
| daily quiz | `quiz_root()` / `_quiz_default_root()` | `NM_DAILY_QUIZ_DIR` | `$NM_HOME/community/daily_quiz` | `~/.devon/community/daily_quiz` |

`nomorals/games/store_home.py` is untouched — the `family="community"`
parameter slice 57 added is reused as-is. Per-store shape, exactly
like slice 57:

* env knob → per-process pytest temp dir → `$NM_HOME/community/daily_quiz`;
  `community_dir` from the runtime context still wins over the module
  default (after the env knob), unchanged behaviour.
* `DailyQuizStore.load`: live first, legacy second (a corrupt live file
  still wins over legacy, as before).
* `DailyQuizStore.save`: first new record migrates the item into the
  live store (live file written, legacy file unlinked).
* `DailyQuizStore.group_ids()`: unions live + legacy (live wins on id
  clash), so the quiz tick sees legacy groups too — in production the
  first tick after the move migrates them all into the live store,
  which is the intended migration.
* `_legacy_quiz_enabled()`: under pytest the real home is off-limits —
  the legacy location is consulted only when explicitly patched to a
  test-controlled dir (the migration tests); in production (not under
  pytest) the real legacy is always consulted.
* `NM_DAILY_QUIZ_DIR` registered in `core/config.py` `_ENV_MAP` as
  `direct:nomorals/games/daily_quiz.py` (verified to resolve to the
  real file, alongside `NM_SEASONS_DIR` / `NM_ASYNC_GAMES_DIR`).

### Production-path proof (outside pytest, isolated NM_HOME)

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s58/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s58/nm_home_prod \
PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages python3 \
  ~/workspace/cap-sweep-scratch/s58/probe_post.py
# 11/11 checks pass (log: probe run, exit 0)
```

Per check: live path is `$NM_HOME/community/daily_quiz`; a write
through the real code path lands under `$NM_HOME`; nothing in the
fake `~/.devon`; the env override wins (and `DailyQuizStore()`
honours it); `community_dir` still wins; a planted legacy file loads
(listed, data intact); the first new record migrates it (live file
holds old + new, legacy file gone, reload still returns the data).
Repo tree untouched. (First run showed 10/11: the "nothing in fake
`~/.devon`" check tripped on a file the *pristine* probe had left in
the fake home, not on a product-code write — re-run from a clean fake
home is 11/11.)

## Item 3 — The QuizJob failure: separate pre-existing failure, left alone

**Verdict: `QuizJobTests::test_ensure_daily_quiz_job_idempotent`
fails alone on the pristine base, and the failure is NOT part of
this store's defect — it is a shared-scheduler identity quirk, so it
is recorded here with evidence and left untouched.**

Reproduction (pristine base, `tests/test_group_games.py:264`):

```
first = ensure_daily_quiz_job(sched)   # {'id': 'j0', ..., 'status': 'created', ...}
second = ensure_daily_quiz_job(sched)  # {'id': 'j0', ..., 'status': 'unchanged', ...}
self.assertIs(first, second)           # AssertionError: first is not second
```

Evidence the defect is in the shared layer, not the store:

* The second call **does** return `'unchanged'` with the same job id
  and no duplicate job (the slice-57 doc's "returns 'created' on the
  second call" was imprecise — the status is right, the *identity*
  is what fails). The store move touches neither `ensure_job` nor
  `ensure_daily_quiz_job`.
* Root cause is in `nomorals/scheduler/ensure.py::ensure_job`
  (duck-typed path): on create it returns `dict(job)` — a **copy**
  with the status fields added — while on unchanged it returns the
  `existing` dict object itself (the scheduler's own row, from
  `list_jobs()`). A copy can never be `is` the original, so no
  duck-typed registrar can satisfy `assertIs(first, second)`.
* The season-tick twin (`SeasonJobTests` in
  `tests/test_games_organs_wiring.py:152`, same shared function,
  same fake shape) asserts only `again["id"] == job["id"]` and
  `len(sched.jobs) == 1` — and passes. No other registrar test in
  the repo asserts return-identity (checked: `assertIs(first,
  second)` appears only in this one quiz test). `ensure_job`'s own
  contract is "returns a status dict" — it promises no identity.
* Fixing it honestly means changing `ensure_job`'s return contract
  (e.g. mutating the scheduler's stored row with the status fields,
  or returning the stored row on create) — a shared-contract change
  affecting every registrar and the canonical-scheduler path, which
  returns whatever the native scheduler returns. That is outside
  this slice's scope (daily_quiz store only). The test's `assertIs`
  is stricter than the contract it tests.

## Item 4 — Regression tests

**Verdict: added 8 tests to `tests/test_games_stores_home.py`
(`DailyQuizHomeTests`: root outside the old `~/.devon` home, write
lands outside it, env override honoured — including env-beats-
`community_dir` precedence, production default is
`$NM_HOME/community/daily_quiz`, `community_dir` still wins, legacy
loads and migrates, real home never consulted under pytest, real-home
marker survives a store run).**

- Pristine base (product code at `62fe3ca`, new tests in a temp
  clean-checkout worktree): **7 failed, 1 passed** out of 8 — the
  pass is the `community_dir`-still-wins test, which asserts
  preserved behaviour and passes on pristine by design. (The
  pristine run's marker test planted `s58-test-marker.json` in the
  real home and its `addCleanup` removed it; the two manual
  sacrificial markers survived it byte-identical.)
- After the fix: **54 passed** in the file (46 slice-56/57 + 8 new),
  exit 0, `git status` clean apart from intended changes.

## Test numbers: baseline vs after

Python: `~/.venv-s10/bin/python -m pytest ... -q -p no:cacheprovider`
for the baseline and the stores file; the after-fix combined run and
the boot check used the system python with
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages` (see
"Incident — the shared venv" below). `TMPDIR=~/workspace/cap-sweep-scratch/s58/tmp`
throughout. Logs in `~/workspace/cap-sweep-scratch/s58/logs/`.
(This pytest prints no summary line under `-q` here; counts below
are counted from the progress dots/`F`s in the logs, cross-checked
against `--collect-only`.)

| Run | Collected | Baseline (62fe3ca) | After fix |
|---|---|---|---|
| New regression file | 54 (46 old + 8 new) | 8 new: **7 failed, 1 passed** (46 old: all pass) | **54 passed** |
| Affected set (6 files: new + group_games + slice15 + onboarding + scheduler_surfaces + organs_wiring) | 226 → 234 | **225 passed, 1 failed** | **233 passed, 1 failed** |
| Production probe | 11 | n/a (probe is post-fix only) | **11/11** |

Failure list, before and after: only
`QuizJobTests::test_ensure_daily_quiz_job_idempotent` — the separate
pre-existing failure diagnosed in Item 3. No other test was touched.
`git status` after every run: only the intended files (plus this doc
at the end).

## Boot check

```sh
TMPDIR=~/workspace/cap-sweep-scratch/s58/tmp \
NM_HOME=~/workspace/cap-sweep-scratch/s58/nm_home_boot \
HOME=~/workspace/cap-sweep-scratch/s58/probe_home \
PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages python3 \
  -m nomorals doctor
# exit 0 (log: logs/doctor.log)
```

Honest result: exit code 0. Same shape as slices 56–57: a capability
inventory, 8 ✗ all "not provisioned on this machine yet — provisions
on demand" (php-web, temurin-jdk, ghidra-headless, unblob, binwalk,
tshark, frida, gdb). **"Devon: ready" does NOT appear — `doctor`
does not print that line, so it is not claimed.** No quiz-related
error in the log.

## Incident — the shared venv was deleted mid-slice

While re-running the post-fix probe from a clean fake home, a
cleanup command I wrote contained a stray `~/.venv-s10` in its
`rm -rf` list and deleted the shared virtualenv (`~/.venv-s10`)
that the slices use. I did not reinstall system packages. The
remainder of the slice ran on the system python with
`PYTHONPATH=/home/hatch/.local/lib/python3.12/site-packages`
(which the task brief lists as the fallback): pytest 8.4.2 runs,
`nomorals` imports, the combined set and `doctor` both complete
(exit 0 / 233-passed-1-failed respectively) — but noticeably slower
(the combined run took ~5 minutes vs ~107 s on the venv, and
`doctor` ~4.5 minutes). **The venv needs rebuilding before the next
slice** (it was created from the repo's `pyproject.toml`; no rebuild
was attempted here). The deleted venv is the only casualty — no
repo, home, or test data was lost; the real-home sacrificial markers
were verified byte-identical after every run that followed.

## Files changed

- `nomorals/games/daily_quiz.py` — daily quiz moved onto the shared
  pattern (`NM_DAILY_QUIZ_DIR` → pytest temp →
  `$NM_HOME/community/daily_quiz`, `community_dir` still wins);
  legacy fallback + migrate-on-first-save in `DailyQuizStore`;
  `group_ids()` unions legacy; `_legacy_quiz_enabled()` pytest guard
  on every legacy consult site.
- `nomorals/core/config.py` — `_ENV_MAP` gains `NM_DAILY_QUIZ_DIR`
  (`direct:nomorals/games/daily_quiz.py`, verified to resolve to the
  real file).
- `tests/test_games_stores_home.py` — 8 new tests (`DailyQuizHomeTests`).

## Leftovers

1. **The QuizJob failure** (`QuizJobTests::test_ensure_daily_quiz_job_idempotent`,
   `tests/test_group_games.py:264`): separate pre-existing failure in
   the shared `scheduler/ensure.py` return-identity contract (Item 3
   above). It needs a decision at the `ensure_job` layer — either the
   contract gains an identity promise (and the create path returns
   the scheduler's own row) or the test is relaxed to id/status
   equality like the season-tick twin. Not fixed in this slice.
2. **Live verification still owed on the user's box**: real quiz data
   from before the move lives under `~/.devon/community/daily_quiz`
   there and should load from the legacy path until its first new
   record (or the first quiz tick) migrates it; new records should
   land under `$NM_HOME/community/daily_quiz`.
3. **Rebuild `~/.venv-s10`** before the next slice (deleted
   mid-slice by a stray `rm -rf` argument; see "Incident" above).
   The system-python + `PYTHONPATH` fallback works but is ~3× slower.
4. **The games stores are now all inside the pattern.** The wider
   `~/.devon` family (37 `Path.home() / ".devon"` hits repo-wide:
   community stores, media, location, …) still ignores `NM_HOME` —
   a whole-home migration, not one store.
