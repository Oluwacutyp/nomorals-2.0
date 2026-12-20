# Caps sweep — slice 204: live `dj_request` handler gets `priority=True` + a never-raise token-banking fallback

## What this slice did

The slice-178 leftover, verbatim: "live inline handler lacks
`priority=True` + never-raise token-banking fallback (behaviour
change, not cleanup)". Slice 176 pinned the `dj_request`
pending-ask tail (50 sparks, token banked) — test-only. This
slice is the production side of that pin: the LIVE inline
handler in `_control_gshop`
(`nomorals/agents/partner/runtime_group.py:21363`, now
`:21363–21413`) now queues the track with `priority=True` and
never raises out of a paid buy — any failure falls back to
banking the token, in the exact shape the removed
`_gshop_dj_request` used.

Two pin tests were added in
`tests/test_games_economy_branch.py` (same rig as slice 176's
pins). No other handler, no other pending-ask kind, no other
queue item was touched; the 50-spark amount, the pending-ask
tail, and every reply string on the normal paths are
byte-identical.

Worktree `~/workspace/nomorals-2.0-gc-s204`, base `00bb8409`
(slice 203 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s204/tmp`. All probes used an
isolated `NM_HOME`.

## Census — the handler, its siblings, and what `priority=True` is

### The live handler (base lines 21363–21391)

```python
if item_id == "dj_request":
    from ...community.parties import grant_dj_request_token
    grant_dj_request_token(key, user_id,
                           store=dj_manager.store)
    if dj_track:
        party = dj_manager.store.live(key)
        if party is not None:
            track = dj_manager.request_track(
                party, user_id, dj_track)
            if track is not None:
                return (f"🎧 DJ Request bought — "
                        f"**{track['title']}** jumps the "
                        "party queue!")
        return ("🎧 DJ Request bought and banked — ...")
    return ("🎧 DJ Request bought — ...")
```

Two defects, both proved by rig below:

1. **No `priority=True`.** There is no handler-registration
   mechanism with a priority flag anywhere in
   `runtime_group.py` — `grep -n "priority=True"` over the file
   returns 0 hits, and no dispatcher in the tree honours such
   a flag on these handlers. The only `priority=True` in the
   relevant production code is the `request_track(..., priority=True)`
   kwarg: `PartyManager.request_track(party, member, title, priority=False)`
   (`nomorals/community/parties.py:773`) puts a priority track
   at the front of the queue (`Party.queue_ranked`, `:336–348`:
   priority first, then votes desc, ties by earliest request).
   The removed `_gshop_dj_request` (base `49b43c64`, removed by
   slice 178) called it with `priority=True`; the live handler
   did not. The other production `request_track` callers
   (`parties.py:2102, 2304`, `party_jobs.py:182`) correctly omit
   it — plain `/party` requests are supposed to spend a banked
   token instead. The shop handler is the one place the jump
   must be unconditional: it is a paid jump.
2. **No never-raise fallback.** The handler had no
   `try`/`except` at all. `buy_status` charges the 50 sparks
   at `:21349`, before the handler runs — so a raise from
   `grant_dj_request_token`, `store.live`, or `request_track`
   escaped `_control_gshop` after the charge: the buyer paid
   and got no reply and no token. The token-banking call
   itself, `grant_dj_request_token` (`parties.py:1718`) →
   `PartyStore.grant_dj_token` (`:508`), never raises on
   `OSError` (logs, returns 0) — but it can raise on anything
   else, and `store.live` / `request_track` / `store.put` can
   raise outright.

### Why the fix reorders grant-after-queue (one purchase = one jump)

Without `priority=True` the jump depended on the token
round-tripping through the store: `request_track` with
`priority=False` spends the just-granted token via
`take_dj_token` (`parties.py:792`) to make the track priority.
So the naive fix — grant first, then `request_track(...,
priority=True)` — would hand the buyer a priority track AND
a banked token: a double jump for one purchase, more than
either the live handler or the removed method ever gave.
The removed method granted the token ONLY when the track did
not queue (no party / queue refused / no title). This slice
copies that shape exactly: try the queue first with
`priority=True`; grant the token only if the track did not
queue. Net token counts are identical to today in every path
(live success: 0 tokens; refused / no party / no title: 1),
and every normal-path reply string is unchanged.

### Sibling tails and the fallback shape

The fallback is the removed `_gshop_dj_request`'s shape, not
an invention: outer `try`/`except Exception` around the whole
fulfilment, and on exception a best-effort re-grant through a
fresh `PartyStore` built from `_party_root(self.context)`
(nested `try`/`except: pass`), returning the banked reply
`"🎧 DJ Request banked — your next /party request jumps the
queue."` The other shop tails use a different failure shape —
refund via `economy.award` (`party_theme_vote`,
`custom_sticker`, `custom_emoji`) — which is wrong here: the
shelf promises the jump, and a token banked for the next party
is the value when the queue cannot take the track now. The
wrap covers the queue attempt as well as the banking step,
because the charge is already taken either way — a raise from
`live()` or `request_track` loses the paid buy just as surely
as a raise from the grant.

### Covering tests

| test | file | covers |
|---|---|---|
| `test_gshop_dj_request_asks_for_arg_without_arg` | `tests/test_games_economy_branch.py:987` | slice 176 pin: bare buy, pending ask, completion, 50 sparks, 1 token, no live party |
| `test_gshop_dj_request_banks_token_without_party` | `tests/test_party_theme_dj.py:670` | direct buy with track, no party: banked reply, −50, 1 token |
| `test_gshop_dj_request_jumps_queue_without_token_roundtrip` | `tests/test_games_economy_branch.py` | **this slice**: live party + voted rival, grant no-op'd → track priority, ranked first |
| `test_gshop_dj_request_never_loses_paid_buy_to_failure` | `tests/test_games_economy_branch.py` | **this slice**: grant raises (no party) and `request_track` raises (live party) → banked reply, no exception, 1 token via fallback |
| `request_track` priority tests | `tests/test_listening_party.py:226–237` | `request_track(..., priority=True)` outranks votes at the manager level |

## What changed

| File | Change |
|---|---|
| `nomorals/agents/partner/runtime_group.py` | Live inline `dj_request` handler (`:21363–21413`): queue attempt first with `request_track(..., priority=True)`; token granted only when the track does not queue; whole body in `try`/`except Exception` with the removed method's fallback (fresh `PartyStore` re-grant, best effort, banked reply). Reply strings on all normal paths unchanged. (+41 / −18) |
| `tests/test_games_economy_branch.py` | Two pin tests after slice 176's `test_gshop_dj_request_asks_for_arg_without_arg` (same `_gshop_rig`, funded to 305): `test_gshop_dj_request_jumps_queue_without_token_roundtrip` (live party, rival track with 2 votes, grant patched to a no-op) and `test_gshop_dj_request_never_loses_paid_buy_to_failure` (grant raises, no party; `request_track` raises, live party). (+87) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,319 → **53,321** (+2 pin tests), total lines 2,263,402 → **2,263,473** (+71 counted), `nomorals/` lines 1,472,274 → **1,472,287** (+13 counted); test files 2,561, total files 5,868, `nomorals/` files 3,280 (unchanged); date/branch → 2026-12-19 `feat/games-classes-improve-slice204`. |
| `docs/CAPS_SWEEP_SLICE204.md` | This doc. |

No `.py` file was added or removed between regen and commit.
No other handler, pending-ask kind, or queue item touched.

## Probe evidence — rigs fail on base, pass after

Probe: `~/workspace/cap-sweep-scratch/s204/probe_204.py`
(same `_gshop_rig`, funded to 305; live party via
`_party_manager(rt.context)` + `create_party`/`start_party`,
rival track by "99" with 2 votes), run from the worktree with
`PYTHONPATH` pointed at the worktree and the `nomorals.__file__`
guard asserting the worktree copy. `diff probe_before.log
probe_after.log` shows the happy paths byte-identical and only
rigs 3–5 changing FAIL → PASS.

### Before (base `00bb8409`)

```
1 happy-no-party: PASS "🎧 DJ Request bought and banked — ..." bal 305 -> 255 tokens 1
2 happy-live-party: PASS '🎧 DJ Request bought — **Midnight City** jumps the party queue!' bal 305 -> 255 track-priority True ranked-first-by 55 tokens 0
3 ordering (grant no-op): FAIL '🎧 DJ Request bought — **Midnight City** jumps the party queue!' track-priority False ranked-first-by 99 tokens 0
4 banking-failure (grant raises): FAIL — exception escaped after the charge:
    RuntimeError: token store exploded  (runtime_group.py:21365, grant_dj_request_token)
5 queue-failure (request_track raises): FAIL — exception escaped after the charge:
    RuntimeError: queue exploded  (runtime_group.py:21370, request_track)
SUMMARY: happy ×2 PASS, ordering/banking-failure/queue-failure FAIL
```

Rig 3 is the sharpest: the reply *claims* "jumps the party
queue!" while the track queues `priority=False` behind the
voted rival — the buyer paid 50 sparks for a jump that never
happens, because the jump depended on the token round-trip
and the grant never landed. Rigs 4–5: the exception escapes
`_control_gshop` after the 50-spark charge, so the buyer gets
no reply at all.

### After (head)

```
1 happy-no-party: PASS "🎧 DJ Request bought and banked — ..." bal 305 -> 255 tokens 1
2 happy-live-party: PASS '🎧 DJ Request bought — **Midnight City** jumps the party queue!' bal 305 -> 255 track-priority True ranked-first-by 55 tokens 0
3 ordering (grant no-op): PASS '🎧 DJ Request bought — **Midnight City** jumps the party queue!' track-priority True ranked-first-by 55 tokens 0
4 banking-failure (grant raises): PASS '🎧 DJ Request banked — your next /party request jumps the queue.' bal 305 -> 255 tokens 1
5 queue-failure (request_track raises): PASS '🎧 DJ Request banked — your next /party request jumps the queue.' bal 305 -> 255 tokens 1
SUMMARY: all 5 PASS
```

Happy paths are byte-identical before/after (same replies,
same 305 → 255 balances, same token counts: 1 with no party,
0 with a live party — the reorder keeps one purchase to one
jump). The pin tests were written first and proved FAIL on
base production (`newtests_base.xml`: both FAILED, with the
`RuntimeError: token store exploded` traceback escaping at
`runtime_group.py:21365`); they pass on head
(`newtests_head.xml`: 2/2). One test-authoring fix along the
way, not production: leg 2 of the never-raise pin first reused
`tmp_path`, so leg 1's fallback token was still banked there
and the count read 2 instead of 1 — leg 2 now uses a fresh
`tmp_path / "leg2"` rig.

## Before / after

### The file — `tests/test_games_economy_branch.py` (46 → 48 tests)

| | before (pristine base, 3 runs) | after (3 runs) |
|---|---|---|
| full file | **46/46** passed ×3 (`file_base_1/2/3.xml`) | **48/48** passed ×3 (`file_after_1/2/3.xml`) |

### Neighbours — economy files (6 files, 109 → 111 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 109 | 111 (+2 pins) |
| passed / failed / skipped | **109 / 0 / 0** (`econ_neigh_before.xml`, ~241 s) | **111 / 0 / 0** (`econ_neigh_after.xml`, ~243 s) |

Failure sets identical (empty both sides).

### Neighbours — dj/gshop files (3 files, 65 tests)

`test_party_theme_dj.py`, `test_groups_tier2.py`,
`test_deadthings_wiring.py` — every test file that mentions
`dj_request` or `gshop_arg`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 65 | 65 |
| passed / failed / skipped | **62 / 3 / 0** (`dj_neigh_before.xml`) | **62 / 3 / 0** (`dj_neigh_after.xml`) |
| failures (identical both sides) | `test_gshop_theme_vote_refuses_without_arg` (pins the superseded "needs …" refusal wording slice 159 replaced with the pending-ask prompt — never updated); `test_party_request_cap`, `test_earn_caps_enforced` (assert caps the no-caps rule removed) | same three, same causes |

All three fail at pristine base — pre-existing, unrelated,
untouched. (Not in the brief's named pre-existing list, but
proven at base by the same run, so recorded here.)

### Neighbours — standard 9-file set (250 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 250 | 250 |
| passed / failed / skipped | **249 / 0 / 1** (`neighbours_before.xml`, ~202 s) | **249 / 0 / 1** (`neighbours_after.xml`, ~195 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | `test_9_boomplay_search_live` (same test, same live-search cause: site_error) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.

### Ruff on the touched files

Base-blob comparison (slice-161–169 lesson): `git show
00bb8409:<file>` extracted to scratch and ruffed with
`--config pyproject.toml` from inside the worktree (so the repo
config applies — a `--isolated` run from scratch picked up a
different rule set and was discarded), vs the worktree files
after the edit, same invocation. Normalised diffs (line numbers
stripped) are empty for both files.

| | base blob | after |
|---|---|---|
| `nomorals/agents/partner/runtime_group.py` | 56 findings (`ruff_base_runtime.txt`): 33 × I001, 6 × SIM105, 5 × F541, 3 × SIM102, 3 × F401, 2 × B007, 2 × SIM108, 1 × F841, 1 × SIM113 | 56 findings (`ruff_after_runtime.txt`): identical codes, counts and messages |
| `tests/test_games_economy_branch.py` | 9 findings (`ruff_base_test.txt`): 4 × I001, 4 × F401, 1 × F841 | 9 findings (`ruff_after_test.txt`): identical codes, counts and messages |

Identical before and after: all findings are pre-existing, none
on any changed line. Nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,319 → **53,321** (+2, the pin tests), test files
2,561 (unchanged), total files 5,868 (unchanged), total lines
2,263,402 → **2,263,473** (+71 counted; the diff is +128 raw
lines — +41/−18 production, +87 test — of which blank/comment
lines do not count), `nomorals/` lines 1,472,274 →
**1,472,287** (+13 counted). Pasted into `README.md` (3 spots)
and `docs/SUITE_RUNTIME.md` (date/branch → 2026-12-19
`feat/games-classes-improve-slice204`) in the same commit, and
`tests/test_stale_numbers.py` passes **7/7** after regen
(`stale_after.xml`). No stale figure remains in either doc
(grep for `slice203`, `53,319`, `2,263,402`, `1,472,274`
returns nothing). No `.py` file was added or removed between
regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`, run
from inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s204/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 03:02:21 → 03:06:33 UTC (252 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 62.2GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–203. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s204/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` (or
`PYTHONPATH=<base extraction>` for the base-production runs)
from inside the relevant tree with a `nomorals.__file__` guard
asserting the worktree/extraction copy on the probe. No run
resolved to the wrong checkout. One adjacent trap was caught
and discarded: the first ruff-after run was executed with
`--isolated` from scratch, where ruff discovered a different
rule set (S110 findings); both ruff runs were re-done with
`--config pyproject.toml` from inside the worktree under the
repo config (56/9 findings both sides, identical). The probe's
first after-run also failed on a missing `WT` env var
(`KeyError: 'WT'` — the guard doing its job); it was re-run
with the env set.

## Leftovers

- `tests/test_party_theme_dj.py::test_gshop_theme_vote_refuses_without_arg`
  pins the superseded "needs …" refusal wording for a bare
  `party_theme_vote` buy; slice 159 replaced that refusal with
  the pending-ask prompt, and the test was never updated. It
  fails at pristine base. Fixing it is a test update in another
  file's tail, out of this slice's one-handler scope.
- `tests/test_groups_tier2.py::test_party_request_cap` and
  `test_earn_caps_enforced` assert caps the standing no-caps
  rule removed. They fail at pristine base; out of scope.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–203's leftovers too).
- The 46 pre-existing social-organ failures, the 15-failure
  commerce set, and
  `test_commitments_household_honest_when_unmerged` are likewise
  untouched and unclaimed (named in the brief; not re-run here
  — the neighbour sets above are the regression check for this
  slice's one handler).
- Ruff on `nomorals/agents/partner/runtime_group.py` still
  carries the 56 pre-existing findings (33 × I001, 6 × SIM105,
  5 × F541, 3 × SIM102, 3 × F401, 2 × B007, 2 × SIM108, 1 × F841,
  1 × SIM113) and `tests/test_games_economy_branch.py` the 9
  pre-existing findings (4 × I001, 4 × F401, 1 × F841) —
  untouched, out of scope.
