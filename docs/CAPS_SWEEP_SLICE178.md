# Caps sweep — slice 178: remove the unreachable second `dj_request` handler

## What this slice did

The slice-176 leftover: `_control_gshop`
(`nomorals/agents/partner/runtime_group.py`) carried two
`dj_request` handlers — a first inline handler (grant the token,
try the live party queue) and a second one below it
(`return self._gshop_dj_request(key, user_id, arg)`). The second
was unreachable: the first returns in every path. This slice
removes the dead call site **and** the now-callerless
`_gshop_dj_request` method, and repoints the two comments that
named the method at the live inline handler. No behaviour change:
the observable `dj_request` flow is proven identical before and
after by probe and by the slice-176 pins. No new test was added —
the existing pins already cover the live behaviour (see below);
a test asserting the dead branch is gone would test the absence
of dead code, not behaviour, so none was written.

Worktree `~/workspace/nomorals-2.0-gc-s178`, base `49b43c64`
(slice 177 head), venv `~/.venv-s10` (verified
`nomorals.__file__` is the worktree copy on every probe and pytest
run — see the editable-install trap note below).
`TMPDIR=~/workspace/cap-sweep-scratch/s178/tmp`. All probes used an
isolated `NM_HOME`.

## Diagnosis — unreachability, proved three ways

### 1. Path trace through the first inline handler

The first handler (`runtime_group.py`, base lines 21410–21438,
now 21363–21391) is:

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
        return ("🎧 DJ Request bought and banked — your "
                "next /party request jumps the queue. "
                "(That track couldn't be queued just now; "
                "the token is safe.)")
    return ("🎧 DJ Request bought — your next track "
            "request jumps the party queue!")
```

Every path out of it:

| path | outcome |
|---|---|
| `dj_track` truthy, party live, track queued | `return` "jumps the party queue!" |
| `dj_track` truthy, party live, track refused (`None`) | falls past the inner `if`, `return` "bought and banked" |
| `dj_track` truthy, no live party | skips the inner `if`, `return` "bought and banked" |
| `dj_track` falsy | skips the `if dj_track:` block, `return` "bought — your next track request jumps the party queue!" |
| any of `grant_dj_request_token`, `store.live`, `request_track` raises | exception propagates out of `_control_gshop` — control never falls through to the next statement |

And the second handler is guarded by the *identical* condition
(`if item_id == "dj_request":`), so it can only be entered if the
first block is entered and falls through — which never happens —
or if the first condition is false, which makes the second false
too. The second handler (base lines 21439–21443) is unreachable
in all cases. (`dj_manager` cannot be `None` here either: the
parse block above sets it whenever `item_id == "dj_request"` or
starts with `"dj_request "`, so the `store=` argument is always
set by the time the first handler runs.)

### 2. Caller grep — the method has no other caller

`grep -rn "_gshop_dj_request"` over the whole tree finds only:

- the definition (`runtime_group.py:21247`, base)
- two comments naming it (`:21347`, `:21383` — repointed by
  this slice)
- the dead call site (`:21443`, base — removed by this slice)

No test calls the method: the two test names containing the
string (`test_gshop_dj_request_asks_for_arg_without_arg` in
`tests/test_games_economy_branch.py:987`,
`test_gshop_dj_request_banks_token_without_party` in
`tests/test_party_theme_dj.py:670`) drive `_control_gshop`, never
the method. No subclass exists (`RuntimeGroupMixin` has no
subclass in the tree), no doc references it outside the slice-176
leftover note itself. The method is pure dead code: its logic
(bank a priority token, queue the track if a party is live) is
fully subsumed by the live inline handler, which is the
test-pinned implementation — so the method was removed too,
rather than kept as a "seam" whose docstring would promise
behaviour the dispatch never delivers. (One behavioural
difference is worth recording for the next reader: the removed
method called `request_track(..., priority=True)` and wrapped
everything in a never-raise fallback; the live inline handler
calls `request_track` without `priority=True` and has no such
guard. That is the live, pinned behaviour — not something this
cleanup changes — but if the never-raise guarantee is ever wanted
back, it belongs on the inline handler, not on a resurrected
method.)

### 3. History — which handler is the "real" one

- `416e866f` (2026-12-11, "Music rebuild to standalone depth"):
  introduced `_gshop_dj_request` and the dispatch call
  `return self._gshop_dj_request(key, user_id, arg)` — that call
  site was the live handler.
- `5fbfcce6` (2026-12-11, "Dead-things revival", a descendant of
  `416e866f`): added the inline handler *above* it — first the
  track-parse / `dj_manager` block, then the post-charge inline
  handler that returns in every path — and did not delete the old
  call site. The old handler has been dead since that commit.
- `4f0beb81` (2026-12-11, "Music universal") also touched the
  method string; slice 159 (`dd03db25`) and slice 176
  (`71a3b938`) later added the arg-gate and pending-ask machinery
  above both handlers without touching either.

So the inline handler is the live one by history as well as by
control flow, and the method-call handler is the leftover.

## What changed

| File | Change |
|---|---|
| `nomorals/agents/partner/runtime_group.py` | Removed the dead `_gshop_dj_request` method (base lines 21247–21292, 46 lines incl. docstring) and the dead second `dj_request` call site (base lines 21439–21443, 5 lines). Repointed the two comments that named the method at the inline handler (`"the inline handler below banks it, never loses it"`; `"(see the inline dj_request handler below)"`). No other line touched: the pending-ask machinery, `_ARG_PROMPTS`, `_resolve_pending_ask`, and every other shop tail are byte-identical. (−54 / +2 lines) |
| `README.md` (3 spots), `docs/SUITE_RUNTIME.md` | Census regen (slice-142 one-step): test functions 53,253 (unchanged), total lines 2,261,340 → **2,261,295** (−45 counted), test files 2,556, total files 5,863, `nomorals/` lines 1,471,804 → **1,471,759** (−45 counted); date/branch → 2026-12-19 `feat/games-classes-improve-slice178`. |
| `docs/CAPS_SWEEP_SLICE178.md` | This doc. |

No `.py` file was added or removed between regen and commit. No
new test: the slice-176 pins already cover the live `dj_request`
behaviour (bare-buy prompt, pending-ask record, completion leg,
50-spark charge, token banking), and the probe below proves the
behaviour identical — a test asserting only that dead code is
gone would be vacuous, so none was added.

## Probe evidence (verbatim, after — identical to before except timestamps)

Probe: `~/workspace/cap-sweep-scratch/s178/probe_178.py` (the
slice-176 rig: same `_gshop_rig`, funded to 305, reply
"Midnight City"), run from the worktree with `PYTHONPATH`
pointed at the worktree and the `nomorals.__file__` guard
asserting the worktree copy. `diff probe_before.log
probe_after.log` shows only the two pending-ask `at` timestamps
differ.

```
=== 'buy dj_request' (balance before: 305) ===
PROMPT: 'which track should jump the party queue? Reply with it — or send `/gshop buy dj_request <your answer>`.'
PENDING_ASK: {'kind': 'gshop_arg', 'item_id': 'dj_request', 'by': '55', 'user_id': '55', 'at': 1797664328.9133928}
BALANCE after bare buy: 305 (delta: 0 )
COMPLETION: "🎧 DJ Request bought and banked — your next /party request jumps the queue. (That track couldn't be queued just now; the token is safe.)"
BALANCE after completion: 255 (delta: -50 )
PENDING_ASK after completion: {}
DJ TOKENS for 55: 1
LIVE PARTY: None
```

The untouched `nickname_change` leg in the same probe is
likewise identical before/after (prompt, 305 → 305 → 285,
nickname `DJ Bola`, ask cleared) — the removal touched nothing
outside the dead `dj_request` branch.

## Before / after

### The file — `tests/test_games_economy_branch.py` (46 tests)

| | before (base) | after |
|---|---|---|
| full file | **46/46** passed (`file_before.xml`, ~39 s) | **46/46** passed (`file_after.xml`, ~29 s) |

### Neighbours — economy files (6 files, 109 tests)

`test_group_economy_system.py`,
`test_group_economy_wiring.py`, `test_social_growth.py`,
`test_community_organs_wiring.py`,
`test_games_economy_branch.py`,
`test_batchb_economy_durability.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 109 | 109 |
| passed / failed / skipped | **109 / 0 / 0** (`econ_neigh_before.xml`, ~261 s) | **109 / 0 / 0** (`econ_neigh_after.xml`, ~273 s) |

Failure sets identical (empty both sides).

### Neighbours — standard 9-file set (249 tests)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before (pristine base) | after (worktree) |
|---|---|---|
| collected | 249 | 249 |
| passed / failed / skipped | **248 / 0 / 1** (`neighbours_before.xml`, ~227 s) | **248 / 0 / 1** (`neighbours_after.xml`, ~282 s) |
| skip | `test_9_boomplay_search_live` (live Boomplay search unavailable: site_error) | `test_9_boomplay_search_live` (same test, same live-search cause) |
| failure | — none | — none |

No slots/computer_loop/wager flake appeared on either side.

### Ruff on the touched file

Base-blob comparison (slice-161–169 lesson): `git show
49b43c64:nomorals/agents/partner/runtime_group.py` extracted to
scratch and ruffed from inside the worktree (so the repo config
applies — an earlier run from `/home/hatch` picked up a
different rule set and was discarded), vs the worktree file
after the edit, same invocation.

| | base blob | after |
|---|---|---|
| `nomorals/agents/partner/runtime_group.py` | 56 findings (`ruff_base_concise.txt`): 33 × I001, 6 × SIM105, 5 × F541, 3 × SIM102, 3 × F401, 2 × B007, 2 × SIM108, 1 × F841, 1 × SIM113 | 56 findings (`ruff_after_concise.txt`): identical codes and counts |

After applying the −47 / −52 line shift from the two removals,
the finding sets are exactly equal; no finding sits in the
removed region and none is on a changed line. All 56 findings
are pre-existing. Nothing outside scope was fixed.

### Census regen + stale numbers

`regen_census.py` (slice-142 one-step, `regen.txt`): test
functions 53,253 (unchanged — no test added or removed), test
files 2,556 (unchanged), total files 5,863 (unchanged), total
lines 2,261,340 → **2,261,295** (−45 counted; the diff is −52
net raw lines, of which 7 were blank/comment lines),
`nomorals/` lines 1,471,804 → **1,471,759** (−45 counted).
Pasted into `README.md` (3 spots) and `docs/SUITE_RUNTIME.md`
(date/branch → 2026-12-19 `feat/games-classes-improve-slice178`)
in the same commit, and `tests/test_stale_numbers.py` passes
**7/7** after regen (`stale_after.xml`). No stale figure remains
in either doc (grep for `slice177`, `53,251`, `2,261,340`,
`1,471,804`, `2026-12-18` returns nothing). No `.py` file was
added or removed between regen and commit.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`, run
from inside the worktree with `PYTHONPATH` pointed at the worktree
and `TMPDIR=~/workspace/cap-sweep-scratch/s178/tmp`.

- Single attempt (`doctor.log`): exit code **0**, captured
  directly, 07:22:15 → 07:27:28 UTC (313 s). No retry needed.
- Output: health report, no tracebacks. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 69.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–123
  and slices 160–177. The ✗ items are all "not provisioned/installed
  on this machine yet — provisions on demand" items, not failures.

- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s178/doctor.log`.

## Editable-install trap (not triggered, guarded anyway)

Every probe/pytest run used `PYTHONPATH=<worktree>` from inside
the worktree with a `nomorals.__file__` guard asserting the
worktree copy on the probe. No run resolved to the wrong
checkout. One adjacent trap was caught and discarded: the first
ruff-after run was executed from `/home/hatch`, where ruff
discovered a different config and reported 298 findings; both
ruff runs were re-done from inside the worktree under the repo
config (56 findings both sides, identical).

## Leftovers

- The live inline `dj_request` handler differs from the removed
  method in two small ways worth knowing if the never-raise
  guarantee is ever wanted back: it calls `request_track`
  without `priority=True`, and it has no try/except fallback
  banking the token on exception. The live behaviour is pinned
  by `test_gshop_dj_request_asks_for_arg_without_arg` and
  `test_gshop_dj_request_banks_token_without_party`; any change
  there is a behaviour change, not a cleanup.
- `tests/test_gapfix_camel.py` (3 chart/job tests) fails at base in
  this cell (`'pil'` rung where `'matplotlib'` is expected;
  matplotlib is not installed here) — pre-existing, unrelated,
  untouched (carried in slices 169–177's leftovers too).
- Ruff on `nomorals/agents/partner/runtime_group.py` still
  carries the 56 pre-existing findings (33 × I001, 6 × SIM105,
  5 × F541, 3 × SIM102, 3 × F401, 2 × B007, 2 × SIM108, 1 × F841,
  1 × SIM113) — untouched, out of scope.
