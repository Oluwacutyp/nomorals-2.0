# Caps sweep — slice 176: pin the two unpinned pending-ask tails (`dj_request`, `nickname_change`)

## What this slice did

The slice-159 leftover: `dj_request` and `nickname_change` share the
`_ARG_PROMPTS` pending-ask branch in
`nomorals/agents/partner/runtime_group.py` (`_control_gshop`) and were
unpinned by any test. Both tails were probed with evidence first, and
both follow the settled prompt-and-complete contract exactly — so this
slice is **test-only**: two new pin tests in
`tests/test_games_economy_branch.py`, in the same shape as slice 159's
gshop pin. No production file was touched, no test skipped, no test
deleted, no assertion weakened.

Worktree `~/workspace/nomorals-2.0-gc-s176`, base `865bb3e8`
(slice 175 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s176/tmp`. All probes used an
isolated `NM_HOME`.

## The map — every tail through the pending-ask branch

`_ARG_PROMPTS` (`runtime_group.py`, in `_control_gshop`) has five
tails:

| item | prompt | pinned by |
|---|---|---|
| `dj_request` | "which track should jump the party queue?" | **this slice** |
| `nickname_change` | "what should your group nickname be?" | **this slice** |
| `custom_sticker` | "what should the sticker show?" | slice 159 |
| `custom_emoji` | "what should the emoji be?" | slice 159 |
| `party_theme_vote` | "which party theme gets your double vote?" | slice 159 |

The branch: a bare `buy <item>` (no arg) records a pending ask
(`kind == "gshop_arg"`, `item_id`, `by == user_id`) via
`_note_pending_ask` and returns the prompt plus the copyable
command `/gshop buy <item> <your answer>` — before any charge.
`_resolve_pending_ask` (`runtime_group.py:18242`, kind
`gshop_arg`) clears the ask one-shot and re-enters `_control_gshop`
with `buy <item> <reply text>`, so the completion leg runs through
the shop's own gates (charge, then effect). Costs from
`STATUS_SHOP` (`nomorals/community/group_economy.py`): DJ Request
50 sparks, Nickname Change 20 sparks.

Note for a future reader: the `dj_request` completion does NOT reach
the second `dj_request` handler (`_gshop_dj_request`, the dead-code
branch after the `pinned_message`/`shout_out` handlers) — the first
inline handler (grant token + try the live queue) returns in every
path. That is pre-existing structure, not something this slice
changed; the probe below pins the live path's behaviour.

## Probe evidence (verbatim, head — identical at base, see below)

Probe: `~/workspace/cap-sweep-scratch/s176/probe_176.py`, run from
the worktree with `PYTHONPATH` pointed at the worktree and the
`nomorals.__file__` guard asserting the worktree copy. Balance
funded to 305 before each tail.

### `dj_request`

```
=== 'buy dj_request' (balance before: 305) ===
PROMPT: 'which track should jump the party queue? Reply with it — or send `/gshop buy dj_request <your answer>`.'
PENDING_ASK: {'kind': 'gshop_arg', 'item_id': 'dj_request', 'by': '55', 'user_id': '55', 'at': 1797659926.917855}
BALANCE after bare buy: 305 (delta: 0)
COMPLETION: "🎧 DJ Request bought and banked — your next /party request jumps the queue. (That track couldn't be queued just now; the token is safe.)"
BALANCE after completion: 255 (delta: -50)
PENDING_ASK after completion: {}
DJ TOKENS for 55: 1
LIVE PARTY: None
```

Bare buy asks, charges nothing, records the ask. The reply
("Midnight City") completes through the shop's own gates: exactly
50 sparks charged, exactly 1 DJ token banked (no live party in the
rig, so the track cannot queue and the token is the value — the
contract the code comments promise), ask cleared.

### `nickname_change`

```
=== 'buy nickname_change' (balance before: 305) ===
PROMPT: 'what should your group nickname be? Reply with it — or send `/gshop buy nickname_change <your answer>`.'
PENDING_ASK: {'kind': 'gshop_arg', 'item_id': 'nickname_change', 'by': '55', 'user_id': '55', 'at': 1797659927.1147473}
BALANCE after bare buy: 305 (delta: 0)
COMPLETION: '✏️ your group nickname is now **DJ Bola** for a week — it rides the group boards.'
BALANCE after completion: 285 (delta: -20)
PENDING_ASK after completion: {}
NICKNAME for 55: 'DJ Bola'
```

Bare buy asks, charges nothing, records the ask. The reply
("DJ Bola") completes: exactly 20 sparks charged, nickname set to
`DJ Bola` (a week, per `set_nickname`), ask cleared.

No production defect in either tail — no refusal, no crash, no
upfront charge, no completion without asking. Both tails behave
per contract, so no production fix belongs in this slice.

## What changed

| File | Change |
|---|---|
| `tests/test_games_economy_branch.py` | Two new pin tests after slice 159's `test_gshop_new_items_ask_for_arg_without_arg`, same shape (settled prompt + copyable command + pending-ask record + unchanged balance/state before completion + completion leg + one-shot proof): `test_gshop_dj_request_asks_for_arg_without_arg` (prompt, record, balance 305 → 305 → 255, 1 DJ token via `PartyStore.dj_token_count`, ask cleared, second reply returns `None` with no second charge/token) and `test_gshop_nickname_change_asks_for_arg_without_arg` (prompt, record, balance 305 → 305 → 285, nickname `""` → `"DJ Bola"`, ask cleared, second reply returns `None` with no second charge/rename). (+66 lines) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,249 → **53,251** (+2 pin tests), total lines 2,261,215 → **2,261,263** (+48 counted of +66 raw lines; blank/comment lines do not count), test files 2,556, total files 5,863, `nomorals/` lines 1,471,798 unchanged; date/branch → 2026-12-18 `feat/games-classes-improve-slice176`. |
| `docs/CAPS_SWEEP_SLICE176.md` | This doc. |

No production file was touched. No `.py` file was added or
removed between regen and commit.

## Before / after

### The new pins — missing at base, passing on base production

The base file (`865bb3e8:tests/test_games_economy_branch.py`) has
44 tests and contains neither pin name (grep: 0 hits). The pins
pass against pristine-base production (`git archive 865bb3e8`
extraction in `base-wt/`, head test file copied in,
`newtests_base.xml`): **2/2 passed** — that is the expected outcome
for a pure pin, as in slice 159: the production behaviour is
already correct at base, so a test pinning the settled contract
must pass on base. The probe run against the base extraction
(`probe_176_base.py`) is identical to the head probe except
timestamps (same prompt text, same pending-ask records, same
−50 / −20 charges, same 1 token / same nickname).

| | on pristine base | after (head) |
|---|---|---|
| `test_gshop_dj_request_asks_for_arg_without_arg` | missing from base file; **passes** on base production | **passed** (`newtests_head.xml`) |
| `test_gshop_nickname_change_asks_for_arg_without_arg` | missing from base file; **passes** on base production | **passed** (`newtests_head.xml`) |

### The file — `tests/test_games_economy_branch.py` (44 → 46 tests)

| | before (base) | after |
|---|---|---|
| full file | **44/44** passed (inside `econ_neigh_before.xml`) | **46/46** passed (`file_after.xml`) |

### Neighbours — economy files (6 files, 107 → 109 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before (pristine base, `base-wt/`) | after (worktree) |
|---|---|---|
| collected | 107 | 109 (+2 pins) |
| passed / failed / skipped | **107 / 0 / 0** (`econ_neigh_before.xml`, ~308 s) | **109 / 0 / 0** (`econ_neigh_after.xml`, ~73 s) |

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
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`, ~219 s) | **248 / 1 / 1** (`neighbours_after.xml`, ~264 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error — same test, same live-search cause) |
| failure | — none | `CasinoDmTests::test_roulette_bet_escrows_and_quit_refunds` (`test_wager_integrity.py`) — the known wager combined-run flake (the quit settled the table instead of refunding; the log carries stale-transaction watchdog noise); **passes alone at base** (`roulette_alone_base.xml`) **and alone at head** (`roulette_alone_after.xml`) |

The before-run's first attempt was lost to a runtime restart
(session `proc_c4845cfe339e`, empty log, no junitxml written) and
was re-run cleanly with output to `neighbours_before.log` — the
re-run is the `neighbours_before.xml` quoted above.

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson): `git show
865bb3e8:tests/test_games_economy_branch.py` extracted to scratch
and ruffed, vs the worktree file after the edit.

| | base blob | after |
|---|---|---|
| `tests/test_games_economy_branch.py` | 9 findings (`ruff_base.txt`): 4 × I001 import sort, 4 × F401 unused import, 1 × F841 unused `out` | 9 findings (`ruff_after.txt`): identical codes, counts and line numbers |

Identical before and after: all 9 findings are pre-existing (the
import blocks and the unused `out` are untouched by this slice),
none on any changed line. Nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,249 → **53,251** (+2, the pin tests), test files
2,556 (unchanged), total files 5,863 (unchanged), total lines
2,261,215 → **2,261,263** (+48 counted; the diff is +66 raw
lines, blank and `#` comment lines do not count),
`nomorals/` lines 1,471,798 → **1,471,798** (unchanged).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-18 `feat/games-classes-improve-slice176`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `slice175`, `53,249`, `2,261,215`
returns nothing). No `.py` file was added or removed between
regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`, run
from inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s176/tmp`.

- First attempt (detached, `doctor.log`): completed with a full
  report, 14 ✓ / 8 ✗, no tracebacks — but its exit code was not
  captured directly (`wait` on a non-child pid), so it is not
  quoted as the result.
- Second attempt (`doctor2.log`, `nm_home_doctor2`): exit code
  **0**, captured directly, 06:26:19 → 06:31:33 UTC (314 s).
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 69.9GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–175. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full logs: `~/workspace/cap-sweep-scratch/s176/doctor.log` /
  `doctor2.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs) from
inside the relevant tree with a `nomorals.__file__` guard asserting
the worktree/extraction copy. The guard caught the trap once live:
the first probe run resolved to the editable install's checkout
(`~/workspace/nomorals-2.0/nomorals`) because the script's own
directory, not the worktree, was `sys.path[0]` — that run was
discarded and re-run with `PYTHONPATH=<worktree>`. No other run
resolved to the wrong checkout.

## Leftovers

- The second `dj_request` handler in `_control_gshop`
  (`return self._gshop_dj_request(key, user_id, arg)`, after the
  `pinned_message`/`shout_out` handlers) is unreachable — the first
  inline `dj_request` handler returns in every path. Pre-existing
  structure, behaviour pinned by this slice's test; removing the
  dead branch is a cleanup for a later slice, not this one.
- The wager flake `test_roulette_bet_escrows_and_quit_refunds`
  (`test_wager_integrity.py`) appeared in the after-run only and
  passes alone at base and head — combined-run order/timing
  flakiness in the 9-file set, unrelated to this slice (same family
  as the slots/wager flakes in slices 173–175).
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–175's leftovers too).
- Ruff on `tests/test_games_economy_branch.py` still carries the 9
  pre-existing findings (4 × I001, 4 × F401, 1 × F841) — untouched,
  out of scope.
