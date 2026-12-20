# Caps sweep — slice 205: re-pin the three stale dj/gshop pins (pending-ask prompt + two removed caps)

## What this slice did

Closes the three failures slice 204 recorded as failing at pristine
base in the dj/gshop neighbour files (`test_party_theme_dj`,
`test_groups_tier2`, `test_deadthings_wiring` — 65 tests, 62/3/0).
All three are the same class — **(a) test pins a superseded
contract, production right** — diagnosed the slice-186 way, one at a
time, with the superseding decision cited per test. No production
code was touched: every re-pin passes against pristine-base
production (`newtests_base.xml`, 3/3), as a stale-pin fix should.
Each re-pin is at the same strength as the old pin, with a negative
control proving it non-vacuous (see "Non-vacuity").

| old test | re-pinned as | superseded by |
|---|---|---|
| `test_gshop_theme_vote_refuses_without_arg` (`test_party_theme_dj.py:661`) | `test_gshop_theme_vote_asks_for_arg_without_arg` | `be5cebec` merge (2026-12-12, pending-ask branch) + slice 159 `dd03db25` (removed the dead refusal branch; re-pinned the sibling tails) |
| `test_party_request_cap` (`test_groups_tier2.py:193`) | `test_party_request_unlimited_by_default` | `5fbfcce6` (2026-12-11, hard `TRACK_REQUEST_LIMIT = 5` → env-driven default 0) + slice 33 `4657173c` (registered the cap, live re-read) |
| `test_earn_caps_enforced` (`test_groups_tier2.py:244`) | `test_earn_unlimited_by_default` | `1bd0b35d` (2026-12-11, "uncapped economy": hard `EARN_CAPS` → opt-in per-group limits, `None` = unlimited) |

Worktree `~/workspace/nomorals-2.0-gc-s205`, base `e8691da7`
(slice 204 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s205/tmp`. All probes used an
isolated `NM_HOME` where applicable.

## Diagnosis, with probe evidence

Probe: `~/workspace/cap-sweep-scratch/s205/probe_205.py`
(`probe_before.txt`), run at base, reusing the two test files' own
rigs (`_gshop_rig`/`_gfund`/`_gmsg` from `test_party_theme_dj.py`,
`_party_manager`/`_verified_economy` from `test_groups_tier2.py`).

### 1. `test_gshop_theme_vote_refuses_without_arg` — stale "needs …" refusal

Failing assertion at base (`three_alone_base.xml`):

```
assert "needs" in out, out
AssertionError: which party theme gets your double vote? Reply with it
— or send `/gshop buy party_theme_vote <your answer>`.
tests/test_party_theme_dj.py:666
```

The bare buy does not refuse at all: it prompts, records a
`gshop_arg` pending ask, and charges Δ0 — exactly the settled
contract slice 159 pinned for the other three tails in
`test_games_economy_branch.py` (`custom_sticker`/`custom_emoji`/
`party_theme_vote`, `test_gshop_new_items_ask_for_arg_without_arg`).
This tail in `test_party_theme_dj.py` was simply never updated when
slice 159 re-pinned the sibling test; it still asserts the wording
of the refusal branch that `be5cebec` shadowed into dead code on
2026-12-12 and slice 159 (`dd03db25`) deleted.

Probe (base production, funded balance 305):

```
1 prompt: 'which party theme gets your double vote? Reply with it — or
  send `/gshop buy party_theme_vote <your answer>`.'
1 pending_ask: {'kind': 'gshop_arg', 'item_id': 'party_theme_vote',
  'by': '55'}
1 balance delta: 0
1 completion: "🗳️ Double vote cast for **Afrobeats** — it now carries
  2 vote(s). Leader for the next party: **Afrobeats**. ..."
1 balance after completion: 265 (delta: -40)
1 standings: [{'name': 'Afrobeats', 'voters': ['55'], 'weight': 2}]
1 pending after completion: {}
```

Re-pin (slice 159's shape, in this file's rig): the per-tail
prompt + the copyable `/gshop buy party_theme_vote <your answer>`
command + the pending-ask record (`kind == "gshop_arg"`,
`item_id`, `by == "55"`) + the unchanged-balance assertion kept at
full strength + a completion leg — the pending ask answered with
plain text `"Afrobeats"` via `_resolve_pending_ask` casts the
double vote and charges exactly 40 (standings weight 2, ask
cleared). Plus `"needs" not in out`: the old refusal wording is
gone. A comment records the old name and why it changed. No
assertion weakened, no test skipped, no production change.

### 2. `test_party_request_cap` — hard 5-request cap removed

Failing assertion at base:

```
assert mgr.request_track(party, "ada", "Song 6") is None  # flood cap
AssertionError: assert {'by': 'ada', 'id': 'trk_a7110533bce4',
  'priority': False, ...} is None
tests/test_groups_tier2.py:199
```

The 6th request queues. The pinned contract predates the no-caps
rule: `TRACK_REQUEST_LIMIT = 5  # per member per party — one person
can't flood the queue` was the constant until `5fbfcce6`
(2026-12-11, "Dead-things revival") made it env-driven defaulting
to 0, and slice 33 (`4657173c`, 2026-12-15) registered it as
`NM_PARTY_TRACK_REQUEST_LIMIT`, 0 = unlimited, re-read at call time
(`track_request_limit()` in `nomorals/community/parties.py:104`;
`env_limit` reads fresh on every call). `request_track` (`:787`)
enforces only `if limit > 0`. This is NOT a protective bound that
kept a finite default: the default is 0 = unlimited, and the cap
exists only when a group opts in — the re-pin asserts exactly that.

Probe (base production):

```
2 default: 10 requests -> 10 queued; 6th is None? False
2 knob=5: 6 requests -> 5 queued; 6th is None? True
2 knob=5 outbox cap line: ["@ada — request cap reached (5). Vote on
  what's queued instead! 🗳️"]
```

Re-pin: default leg — with the env unset, 10 requests all queue
(the old 6th queues too, and so do the 7th–10th) and no "request
cap reached" line appears in the party outbox. Negative-control
leg — with `NM_PARTY_TRACK_REQUEST_LIMIT=5` (monkeypatch), a fresh
party queues 5 and refuses the 6th with the cap line in the
outbox. (The knob behaviour at the manager level is also pinned
independently in `tests/test_caps_slice33.py:785`.)

### 3. `test_earn_caps_enforced` — hard 200 daily earn cap removed

Failing assertion at base:

```
assert econ.award("g1", "ada", 1, "over the cap") is None  # daily cap 200
AssertionError: assert LedgerEntry(id='led_94a276065359', group_id='g1',
  member='ada', kind='earn', amount=1, reason='over the cap', ...) is None
tests/test_groups_tier2.py:247
```

The 201st spark is credited. The pinned contract predates the
no-caps rule: `award` enforced the hard
`EARN_CAPS = {"daily": 200, "weekly": 800}` until `1bd0b35d`
(2026-12-11, "uncapped economy") replaced it with opt-in
per-group limits — `LIMIT_DEFAULTS` (`group_economy.py:145`):
`"earn_daily": None, "earn_weekly": None`, `None` = unlimited —
and `award` (`:904–913`) enforces only a cap the group set
(`if cap is None: continue  # unlimited — the default`).
`EARN_CAPS` is kept as a legacy shape only (comment at `:124`).
Again NOT a protective bound with a finite default: the default is
unlimited, and the cap exists only when the group opts in.

Probe (base production):

```
3 default: award 200 -> True ; award 1 more -> True ; balance: 201 ;
  flags: []
3 knob=200: award 200 -> True ; award 1 more -> True (= is None) ;
  balance: 200 ; flags: ['earn_cap_daily']
```

Re-pin: default leg — award 200, then award 1 more, both succeed,
balance 201, no `earn_cap_daily` flag. Negative-control leg — a
fresh economy with `set_limit("g1", "earn_daily", 200)`: award 200
succeeds, award 1 more returns `None`, balance 200, flag
`earn_cap_daily` present.

## Non-vacuity — every re-pin fails when its contract is reverted

Probe: `~/workspace/cap-sweep-scratch/s205/probe_nonvac.py`
(`probe_nonvac.txt`): each re-pinned test function is run directly
under production patched back toward the old contract; every one
must fail.

```
T1a old-refusal: FAILS as required (Party theme vote needs a theme: ...)
T1b dead-end completion: FAILS as required (None)
T2a hard-cap-5: FAILS as required ()
T2b knob-dead: FAILS as required ()
T3a hard-cap-200: FAILS as required ()
T3b knob-dead: FAILS as required ()
NON-VACUITY: all 6 reversions fail the re-pinned tests
```

- T1a patches `_control_gshop` to return the old `"needs …"`
  refusal → the prompt assertion fails. T1b patches
  `_resolve_pending_ask` to return `None` → the completion leg
  fails (a prompt-only stub would not pass this test).
- T2a forces `track_request_limit()` to 5 → the default leg fails
  (6th refused). T2b forces it to 0 → the knob leg fails (6th
  queues). The test distinguishes capped from uncapped production.
- T3a forces `get_limits()` to `earn_daily=200` → the default leg
  fails (201st refused). T3b makes `set_limit` a no-op → the knob
  leg fails (201st credited). Same distinction, at the economy
  level.

## What changed

| File | Change |
|---|---|
| `tests/test_party_theme_dj.py` | `test_gshop_theme_vote_refuses_without_arg` → `test_gshop_theme_vote_asks_for_arg_without_arg` (line 661): per-tail pending-ask prompt + copyable command + pending-ask record + `"needs" not in out` + unchanged balance + completion leg (plain-text `"Afrobeats"` → double vote, −40, weight 2, ask cleared). Comment records the old name and the superseding decisions. (+29 / −2) |
| `tests/test_groups_tier2.py` | `test_party_request_cap` → `test_party_request_unlimited_by_default` (line 193): default leg (10 requests all queue, no cap line) + knob leg (`NM_PARTY_TRACK_REQUEST_LIMIT=5` → 6th refused with the cap line). `test_earn_caps_enforced` → `test_earn_unlimited_by_default` (line 244): default leg (200 + 1 credited, balance 201, no flag) + knob leg (`set_limit earn_daily=200` → 201st refused, balance 200, flag present). Comments record the old names and the superseding commits. (+50 / −7) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,321 (unchanged — renames only), total lines 2,263,473 → **2,263,507** (+34 counted; raw diff +79/−9, blank/comment lines do not count), `nomorals/` lines 1,472,287 (unchanged); test files 2,561, total files 5,868, `nomorals/` files 3,280 (unchanged); date/branch → 2026-12-19 `feat/games-classes-improve-slice205`. |
| `docs/CAPS_SWEEP_SLICE205.md` | This doc. |

No production code touched. No `.py` file was added or removed
between regen and commit. No other test, no other queue item
touched.

## Before / after

### The three tests alone

| | before (pristine base) | after (3 runs) |
|---|---|---|
| `test_gshop_theme_vote_refuses_without_arg` / re-pinned | **FAILED** at `:666`, `assert 'needs' in 'which party theme gets your double vote? …'` (`three_alone_base.xml`) | re-pinned test **passed** ×3 (`three_alone_after_1/2/3.xml`) |
| `test_party_request_cap` / re-pinned | **FAILED** at `:199`, 6th request queued instead of `None` | re-pinned test **passed** ×3 |
| `test_earn_caps_enforced` / re-pinned | **FAILED** at `:247`, 201st spark credited instead of `None` | re-pinned test **passed** ×3 |

### Pristine-base check for the re-pinned tests

The re-pinned tests **pass** against pristine base production
(`e8691da7`, `git archive` extraction in `base-wt/`, new test
files overlaid, `nomorals.__file__` verified as the extraction,
`newtests_base.xml`, 3/3). That is the expected outcome here, not
a gap: these are stale-pin fixes, not production-bug fixes —
production was already correct at base, so a test pinning the
settled contract must pass on base. The OLD tests are the ones
that fail on base (proven by `three_alone_base.xml`).

### The files — `test_party_theme_dj.py` + `test_groups_tier2.py` (61 tests)

| | before (pristine base) | after (3 runs) |
|---|---|---|
| `test_groups_tier2.py` alone | 26 passed / **2 failed** / 0 skipped (`tier2_before.xml`, 28 tests) | — (in the two-file runs below) |
| both files together | — | **61/61** passed ×3 (`two_files_after_1/2/3.xml`) |

### Neighbours — dj/gshop files (3 files, 65 tests)

`test_party_theme_dj.py`, `test_groups_tier2.py`,
`test_deadthings_wiring.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 65 | 65 |
| passed / failed / skipped | **62 / 3 / 0** (`dj_neigh_before.xml`) | **65 / 0 / 0** ×3 plain (`dj_neigh_after_1/2/3.xml`) and **65 / 0 / 0** isolated `NM_HOME` (`dj_neigh_after_isolated.xml`) |
| failures | the three stale pins, same causes as diagnosed above | **gone — everything else identical** |

### Neighbours — economy files (6 files, 111 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 111 | 111 |
| passed / failed / skipped | **111 / 0 / 0** (`econ_neigh_before.xml`, ~233 s) | **111 / 0 / 0** (`econ_neigh_after.xml`, ~232 s) |

Failure sets identical (empty both sides).

### Neighbours — standard 9-file set (250 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** (`std_neigh_before.xml`) | **249 / 0 / 1** (`std_neigh_after.xml`) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable) | same test, same cause |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): `git show
e8691da7:<file>` extracted to scratch and ruffed with
`--config pyproject.toml` from inside the worktree (so the repo
config applies), vs the worktree files after the edit, same
invocation. Normalised diffs (file names and line numbers
stripped) are empty for both files.

| | base blob | after |
|---|---|---|
| `tests/test_party_theme_dj.py` + `tests/test_groups_tier2.py` | 6 findings (`ruff_base.txt`): 3 × I001, 3 × F401 | 6 findings (`ruff_after.txt`): identical codes, counts and messages |

Identical before and after: all findings are pre-existing, none
on any changed line. Nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,321 (unchanged — renames only), test files 2,561
(unchanged), total files 5,868 (unchanged), total lines
2,263,473 → **2,263,507** (+34 counted; the diff is +79/−9 raw
lines, of which blank/comment lines do not count), `nomorals/`
lines 1,472,287 (unchanged). Pasted into `README.md` (3 spots)
and `docs/SUITE_RUNTIME.md` (date/branch → 2026-12-19
`feat/games-classes-improve-slice205`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.xml`). No stale figure remains in either doc
(grep for `slice204`, `2,263,473` returns nothing). No `.py`
file was added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s205/doctor_home`), run from
inside the worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s205/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 03:26:39 → 03:30:33 UTC (234 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 61.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–204. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s205/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs)
from inside the relevant tree with a `nomorals.__file__` guard
asserting the worktree/extraction copy on the probe. No run
resolved to the wrong checkout. One adjacent trap was caught and
discarded: the first ruff invocation used a bare `ruff` that is
not on PATH in this cell — both ruff runs were re-done with
`~/.venv-s10/bin/ruff` under the repo config (6 findings both
sides, identical).

## Leftovers

- The slice-204 leftover set is now empty: all three failures it
  carried are closed by this slice. No new leftover was created.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–204's leftovers too).
- The 46 pre-existing social-organ failures, the 15-failure
  commerce set, and
  `test_commitments_household_honest_when_unmerged` are likewise
  untouched and unclaimed (named in the brief; not re-run here
  — the neighbour sets above are the regression check for this
  slice's test-only change).
- Ruff on the two touched test files still carries the 6
  pre-existing findings (3 × I001, 3 × F401) — untouched, out of
  scope.
- `test_groups_tier2.py`'s module docstring still says
  "anti-abuse caps enforced" — true in the opt-in sense (the knobs
  still bind when a group sets them), so it was left as-is rather
  than reworded in a test-only slice.
