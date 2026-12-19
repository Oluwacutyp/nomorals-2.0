# Caps sweep — slice 177: `quest_progress` used raw `_period_key` for kind-`quest` quests

## What this slice did

The slice-158 leftover: `quest_progress`
(`nomorals/community/group_economy.py`) compared raw `_period_key`
values in its `kind == "quest"` branch, while the claim site
(`economy_jobs.py`, slice 158) and `claim_quest` use the
member-aware `_quest_period_key` — calendar bucket for
daily/weekly, the member's join epoch for welcome. The latent was
proven real first with a probe, then fixed at the cause in
`quest_progress` only, with a regression test that fails on
pristine base and passes after. No shipped quest was added or
changed — the regression test builds its fixture quest in-test.

Worktree `~/workspace/nomorals-2.0-gc-s177`, base `71a3b938`
(slice 176 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s177/tmp`. All probes used an
isolated `NM_HOME`.

## Diagnosis — three different keys for one period

`_period_key("welcome", ts)` is `f"welcome:{int(ts)}"` — the raw
timestamp embedded in the key. `_quest_period_key(group, member,
"welcome", now)` is `welcome:<join epoch>` — stable for the
member's whole life in the group. The claim site (slice 158) and
`claim_quest` stamp under the join-epoch key; `claim_quest`'s
welcome paid-check counts *any* prior payment of the quest
(once ever). But `quest_progress`'s `kind == "quest"` branch did:

```python
_period_key(q["period"], e.ts) == _period_key(q["period"], now)
```

For welcome that is `welcome:<claim ts>` vs `welcome:<now>` — it
matches only when the claim landed in the same second as the
`now` passed to `quest_progress`. A welcome kind-`quest` quest
would read `have=0` / incomplete forever, so `claim_quest` (which
gates on `quest_progress`) would refuse it and the tick loop would
never nudge or auto-claim it.

Unreachable today, confirmed: only `quest_master` (weekly) has
kind `quest` in the shipped table; the six welcome-chain quests
(`welcome_say_hello` … `welcome_bring_a_friend`, from
`WELCOME_CHAIN`) have kinds `message` / `game_play` /
`helpful_answer` / `event_attend` / `invite_joined`. `GROUP_QUESTS`
(`group_quest_progress`, `group_quest_top_contributor`) are all
weekly, so their raw `_period_key` comparisons are not the same
latent — calendar keys agree there. The other readers of
`quest_progress` (`runtime_group.py` ×2, `economy_jobs.py`,
`group_surface.py`, `tools/economy.py`) only consume the returned
dict, so fixing inside `quest_progress` covers them all.

One subtlety worth recording for the next reader: the literal
one-sided substitution the leftover note suggests — replacing only
the right-hand `_period_key(q["period"], now)` with
`_quest_period_key(...)` — does **not** fix welcome, because the
left-hand side `_period_key("welcome", e.ts)` still embeds the
entry's own raw claim timestamp. The entry side must be bucketed
with the member-aware key too. For welcome that key is the join
epoch for every entry, so every quest the member ever completed
counts — exactly `claim_quest`'s welcome paid-check. For
daily/weekly `_quest_period_key` returns `_period_key(period,
now)`, so the weekly path is byte-identical.

## Probe evidence (verbatim)

Probe: `~/workspace/cap-sweep-scratch/s177/probe_177.py`, run from
the worktree with `PYTHONPATH` pointed at the worktree and the
`nomorals.__file__` guard asserting the worktree copy. Member
joined 30 days before the pinned `NOW` (midday UTC); `helpful_3`
completed and claimed at `NOW` through `claim_quest`; fixture
welcome kind-`quest` quest (`welcome_quest_chain_test`, need 1,
reward 25) registered in-test; progress read at `NOW + 3600`.

### Base (`probe_177_base.log`) — the latent is real

```
JOIN epoch: 1795089599.9999995 (int 1795089599, JOIN was 1795089599)
helpful_3 at NOW: complete=True claimed=False
helpful_3 claimed: entry=yes ts=1797681599.9999995 ref=quest:helpful_3
--- quest_progress at NOW+3600 for fixture ---
have=0 (expected 1: one quest claimed since join)
complete=False (expected True)
claimed=False locked=False claimable=False (expected claimable True)
_period_key('welcome', claim_ts) = welcome:1797681599
_period_key('welcome', NOW+3600) = welcome:1797685199
_quest_period_key(welcome, NOW+3600) = welcome:1795089599
claim stamp key would be '7:welcome_quest_chain_test:welcome:1795089599'
claim_quest fixture at NOW+3600: None (NOT claimable — progress says incomplete)
--- weekly quest_master at NOW+3600 ---
have=3 (expected 3) complete=True (expected True)
```

Three different keys for the same welcome period: the claim stamp
would be `welcome:1795089599` (join epoch), the entry side
compares `welcome:1797681599` (claim ts), the now side compares
`welcome:1797685199`. Progress reads 0, the quest is never
claimable, `claim_quest` returns `None`. Weekly `quest_master`
reads correctly (have=3) — the latent touches welcome only.

### Head (`probe_177_head.log`) — fixed

```
--- quest_progress at NOW+3600 for fixture ---
have=1 (expected 1: one quest claimed since join)
complete=True (expected True)
claimed=False locked=False claimable=True (expected claimable True)
claim_quest fixture at NOW+3600: PAID 25
--- weekly quest_master at NOW+3600 ---
have=4 (expected 3) complete=True (expected True)
```

The weekly `have=4` (vs 3 at base) is correct arithmetic, not a
behaviour change: the fixture claim now succeeds, so it is the
fourth quest claimed in the week (`helpful_3` + fixture +
`event_2` + `invite_1`) and `quest_master` counts it. The
dedicated weekly pin test below proves the weekly counting
itself is unchanged (have==3 with no fixture, both sides).

## What changed

| File | Change |
|---|---|
| `nomorals/community/group_economy.py` | `quest_progress` only: the `period_key` computation (`_quest_period_key`, the member-aware bucket) is hoisted above the `kind == "quest"` branch and reused for the `claimed` lookup (was computed just below); the branch now compares the entry's bucket against that member-aware key. For welcome, every quest-claim earn entry for the member counts (once-ever, like `claim_quest`'s welcome paid-check); for daily/weekly the comparison is `_period_key(period, e.ts) == _quest_period_key(...)` where `_quest_period_key` returns `_period_key(period, now)` — identical to the old code. (+24 / −5 lines, mostly the comment) |
| `tests/test_economy_claim_tick.py` | Two new tests after slice 158's welcome test: `test_welcome_kind_quest_progress_uses_join_epoch_bucket` (fixture welcome kind-`quest` quest, join 30 days ago, claim `helpful_3` at `NOW`, progress at `NOW+3600` → have==1 / complete / claimable / not locked, claim pays 25, claim record keyed `7:welcome_quest_chain_test:welcome:<epoch>`, still claimed a month later, second claim pays nothing) and `test_weekly_quest_master_progress_unchanged` (claim 3 quests, `quest_master` have==3 at `NOW+3600` — passes at base and head identically). The fixture quest is registered with `monkeypatch.setitem(QUESTS, ...)` and removed by the fixture; the shipped quest table is untouched. (+86 lines) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,251 → **53,253** (+2), total lines 2,261,263 → **2,261,340** (+77 counted), `nomorals/` lines 1,471,798 → **1,471,804** (+6 counted), test files 2,556, total files 5,863, date/branch → 2026-12-18 `feat/games-classes-improve-slice177`. |
| `docs/CAPS_SWEEP_SLICE177.md` | This doc. |

No `.py` file was added or removed between regen and commit.

## Before / after

### The regression test — fails on pristine base, passes after

Base production via `git archive 71a3b938` extraction in
`base-wt/`, head test file copied in (`claim_tick_base.xml` vs
`claim_tick_head.xml`):

| | on pristine base | after (head) |
|---|---|---|
| `test_welcome_kind_quest_progress_uses_join_epoch_bucket` | **FAILED** — `assert 0 == 1` at `prog["have"] == 1` | **passed** |
| `test_weekly_quest_master_progress_unchanged` | **passed** | **passed** |

### The file — `tests/test_economy_claim_tick.py` (7 → 9 tests)

| | before (base) | after |
|---|---|---|
| full file | 8 passed / 1 failed (the welcome test) | **9/9 passed** |

### Neighbours — economy files (6 files, 109 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before (pristine base, `base-wt/`) | after (worktree) |
|---|---|---|
| collected | 109 | 109 |
| passed / failed / skipped | **109 / 0 / 0** (`econ_neigh_before.xml`, ~288 s) | **109 / 0 / 0** (`econ_neigh_after.xml`, ~291 s) |

Failure sets identical (empty both sides).

### Neighbours — standard 9-file set (249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base, `base-wt/`) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`, ~248 s) | **248 / 0 / 1** (`neighbours_after.xml`, ~262 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error — same test, same live-search cause) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side this
time (slice 176's wager flake did not recur).

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): `git show
71a3b938:<path>` extracted to scratch and ruffed, vs the worktree
files after the edit.

| | base blob | after |
|---|---|---|
| `nomorals/community/group_economy.py` + `tests/test_economy_claim_tick.py` | 4 findings (`ruff_base.txt`): 1 × F401 unused `dataclasses.field` (:68), 1 × UP037 quoted `"LedgerEntry"` (:466), 1 × I001 import sort (`test_economy_claim_tick.py:9`), 1 × F401 unused `types.SimpleNamespace` (:12) | 4 findings (`ruff_after.txt`): identical codes, counts and line numbers |

Identical before and after: all 4 findings are pre-existing
(the import blocks and the quoted annotation are untouched by
this slice), none on any changed line. Nothing outside scope was
fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,251 → **53,253** (+2, the new tests), test files
2,556 (unchanged), total files 5,863 (unchanged), total lines
2,261,263 → **2,261,340** (+77 counted; the diff is +110 raw
lines, blank and `#` comment lines do not count),
`nomorals/` lines 1,471,798 → **1,471,804** (+6 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-18 `feat/games-classes-improve-slice177`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `slice176`, `53,251`, `2,261,263`,
`1,471,798` returns nothing). No `.py` file was added or
removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`, run
from inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s177/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 06:54:42 → 06:59:14 UTC (272 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, `disk: 69.6GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–176. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s177/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy on the probe. No run resolved to the
wrong checkout.

## Leftovers

- `group_quest_progress` / `group_quest_top_contributor`
  (`group_economy.py:1807` / `:1838`) still compare raw
  `_period_key` values — but only over `GROUP_QUESTS`, which are
  all weekly, so calendar keys agree and there is no welcome
  latent there. If a welcome group quest is ever added, the same
  member-aware treatment would be needed; out of scope here.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–176's leftovers too).
- Ruff still carries the 4 pre-existing findings on the touched
  files (F401 `field`, UP037 `"LedgerEntry"`, I001 import sort,
  F401 `SimpleNamespace`) — untouched, out of scope.
