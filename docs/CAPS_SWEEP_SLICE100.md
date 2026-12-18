# CAPS SWEEP — Slice 100: the CR-7 trio (slice-99 survey leftover)

Slice 100 of the games + system-classes improvement round. Base
`500ae398` (slice 99). Branch `feat/games-classes-improve-slice100`.
One focus area only: the three pre-existing neighbour failures that
share one root — CR-7 strict `capability_mode` rejecting
capability-less tool registrations in `tests/test_fix17_weaknesses.py`.

## 1. Diagnosis (before changing anything)

### The gate

`nomorals/tools/registry.py:3191` (`do_register`): under strict
`capability_mode` (the default), registering a tool with an empty
capability raises

```
ValidationError: tool '<name>': empty capability — declare a real
capability, or capability='none' with read_only=True for a genuinely
public tool
```

The gate is deliberate and fail-closed (CR-7). It is NOT weakened,
no default capability was added, and no test switches the mode off.

### Why `enforce=False` did not save these tests

`ToolRegistry(enforce=False)` only disables call-time policy
enforcement. `capability_mode` is picked independently in
`__init__` (`registry.py:3026`) and defaults to `"strict"` whatever
`enforce` is. The three tests predate strict `capability_mode` and
registered their stubs with no capability at all, so they died at
registration before any assertion ran.

### What capability each tool genuinely needs

The established convention is in the sibling file
`tests/test_batchb_registry_identity.py`, which registers the exact
same-shaped stubs — an `"effect"` side-effecting tool and a `"slow"`
blocking tool, for the same idempotent-replay machinery — with
`capability="fs.write"` (`:40`, `:90`, `:134`, `:150`, `:171`).
`fs.write` is the codebase's conventional minimal capability for a
side-effecting stub tool. No blanket `CapabilitySet.all()` is used
anywhere here; each tool gets exactly that one honest capability.

| Test | Tool | What it does / what the test asserts | Capability declared |
|---|---|---|---|
| `test_13_tool_loop_kills_isolated_tool` (`tests/test_fix17_weaknesses.py:1109`) | `slow_tool` = `_sleep_forever` | Runs forever in an isolated process until the loop kills it; asserts the outcome is `"killed"` (a KNOWN outcome, not `"unknown"`). A long-running stub exercised through the isolated-tool kill path — the same shape as the sibling `"slow"` stub. | `fs.write` |
| `test_14_replay_restores_actual_types` (`:1125`) | `effect` | Appends to `calls` (a write side effect) and returns a dict of typed values (tuple / set / bytes / tuple-keyed dict / frozenset). Asserts the idempotent replay re-executes once and restores the actual types. | `fs.write` |
| `test_14_replay_restores_types_across_restart` (`:1150`) | `effect` (lambda) | Same replay across a fresh registry instance sharing the DB; asserts tuple/set survive the restart. | `fs.write` |

Note on the handoff: it pointed at
`tests/test_agency_adapters_proactive.py:1097/:1120` for the two
`test_14` tests. That was wrong — all three tests live in
`tests/test_fix17_weaknesses.py` (`:1109`, `:1125`, `:1150`).
The `ValidationError` itself is at `nomorals/tools/registry.py:3191`
as stated.

### Fix side: test-side only

No production defect was found. No production registration path
drops a capability a real tool declares — the three registrations
are all in the tests themselves. The fix declares the capability at
registration, the same pattern slices 80–85 used for fixture/test
contexts. Production (`nomorals/tools/registry.py`) is untouched.

## 2. What changed

`tests/test_fix17_weaknesses.py` only (16 insertions, 3 deletions):

* `test_13_tool_loop_kills_isolated_tool`:
  `reg.register("slow_tool", _sleep_forever, description="hangs",
  capability="fs.write")` + comment citing the CR-7 reason and the
  sibling convention.
* `test_14_replay_restores_actual_types`:
  `reg.register("effect", effect, description="effect",
  capability="fs.write")` + comment.
* `test_14_replay_restores_types_across_restart`:
  `reg.register("effect", ..., description="effect",
  capability="fs.write")` + comment.

No other file changed. The four other slice-99 leftovers were NOT
touched (`test_shift_job_idempotent_and_stale_replaced`,
`test_3_settings_carry_location_defaults`,
`test_9_boomplay_search_live`, `test_16_layering_green`).

## 3. Verification

All runs from inside the worktree with
`PYTHONPATH=<worktree>` and
`TMPDIR=~/workspace/cap-sweep-scratch/s100/tmp` (the shared venv
`~/.venv-s10` carries an editable install of `nomorals` pointing at
a DIFFERENT checkout; `nomorals.__file__` was verified to be the
worktree copy,
`/home/hatch/workspace/nomorals-2.0-gc-s100/nomorals/__init__.py`,
before trusting any result).

Note: this pytest prints no trailing `N passed, M failed` summary
line in this cell (dots + failure list only); counts below are
counted from the progress dots, and failure names from the
`FAILED` lines. Logs:
`~/workspace/cap-sweep-scratch/s100/before_main.txt`,
`after_main.txt`, `before_main_failed.txt`,
`after_main_failed.txt`, `before_authority.txt`,
`after_authority.txt`.

### Fail-on-base (base `500ae398`, before the fix)

The three tests in isolation, on base:

```
FAILED tests/test_fix17_weaknesses.py::test_13_tool_loop_kills_isolated_tool
FAILED tests/test_fix17_weaknesses.py::test_14_replay_restores_actual_types
FAILED tests/test_fix17_weaknesses.py::test_14_replay_restores_types_across_restart
```

each with `nomorals.core.errors.ValidationError: tool
'slow_tool'/'effect': empty capability` raised at
`nomorals/tools/registry.py:3191`. That is the fail-on-base proof:
the tests fail on base for the CR-7 reason and pass after. (These
are pre-existing tests being repaired, not new pins of
already-correct behaviour — the before/after movement below is
real failure → pass.)

### Before / after (same command)

`pytest tests/test_agency_adapters_proactive.py
tests/test_agency_authority.py tests/test_fix17_weaknesses.py -q`:

| | total | passed | failed |
|---|---|---|---|
| Before (base `500ae398`) | 115 | 108 | 7 |
| After | 115 | 111 | 4 |

Failure-name `diff` (sorted lists) shows exactly THREE changes,
all removals, zero NEW failures:

* GONE (fixed by this slice):
  `test_13_tool_loop_kills_isolated_tool`,
  `test_14_replay_restores_actual_types`,
  `test_14_replay_restores_types_across_restart`.
* REMAINING (the four slice-99 leftovers, untouched):
  `test_shift_job_idempotent_and_stale_replaced`,
  `test_3_settings_carry_location_defaults`,
  `test_9_boomplay_search_live`, `test_16_layering_green`.

Authority set (`test_agency_authority.py`,
`test_argument_bound_policy.py`, `test_audit_fix_policy.py`,
`test_policy_grant_h3.py`): **102 passed / 0 failed** before and
after (unchanged).

### Order-dependence

* The three tests in reverse order (across-restart,
  actual-types, tool-loop): **3 passed / 0 failed**.
* The three tests in isolation (forward): **3 passed / 0 failed**.
* `test_fix17_weaknesses.py` + `test_batchb_registry_identity.py`
  together: the fix17 side shows only its 3 known leftovers
  (`test_3`, `test_9`, `test_16`); the batchb side shows 8
  failures. Those 8 are NOT order-dependence from this slice:
  `test_batchb_registry_identity.py` alone fails the same 8
  tests on this branch, and on a pristine base-`500ae398`
  checkout (temporary `git worktree`, removed afterwards) it
  fails the identical 8, with an identical sorted failure list
  (`diff` clean). Their cause is different — call-time grant
  (`actor 'a' lacks 'net.out'`) in `_reg_with_db` registries,
  not registration — and out of scope for this slice. The
  batchb file is still the valid convention reference for the
  `capability="fs.write"` stub registration used here.

### Ruff

`ruff check tests/test_fix17_weaknesses.py`: **12 errors before,
12 errors after** — the same pre-existing set (7× I001 import
sorting, 4× E741 ambiguous `l`, 1× F401 unused import); only the
reported line numbers shifted (+13) for the added comment lines.
No new ruff findings. `ruff format --check` still reports the
file would be reformatted, as before (pre-existing, not touched).

### Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s100/tmp/nmhome.uALIJH`):
**exit 0**. Doctor is a health report, NOT a boot — it does not
print "Devon: ready", and none is claimed. What it reported:
NoMorals Core 0.1.0, profile=workstation, database schema v0
(latest v96, 96 pending, read-only — `nm doctor --migrate`
applies), 0 tables, integrity ok; executor 3 process workers;
disk 94.0GB free; optional packages numpy/PIL present, yt_dlp /
torch / transformers / huggingface_hub / peft absent (fallbacks
noted); ffmpeg/ffprobe/git/bwrap/unshare present; native
accelerators missing (pure-Python fallback); one warning that no
LLM provider is configured so Devon runs on the scripted mock
provider (expected in this cell — no provider keys here).
This slice is test-only, so doctor output is unaffected by the
change; it is reported as a health baseline only.

## 4. Leftovers (not fixed here)

* `test_shift_job_idempotent_and_stale_replaced` —
  `ensure_job` identity (`ensure_agency_shift_job` returns a
  fresh dict on the second call, so `job1 is job2` fails).
* `test_3_settings_carry_location_defaults` — Lagos default
  no longer carried by `Settings().location.home_place`.
* `test_9_boomplay_search_live` — live Boomplay search returns
  `[]` with no exception (live-site / cell-environment cause).
* `test_16_layering_green` — `nomorals.games.games.ambitious ->
  nomorals.limits` import (nonexistent module) plus frozen
  layering tests.
* `test_batchb_registry_identity.py` — 8/10 failing on base and
  on this branch alike (call-time grant `actor 'a' lacks
  'net.out'`); a separate, pre-existing defect class, surfaced
  while checking order-dependence. Not in this slice's scope.
