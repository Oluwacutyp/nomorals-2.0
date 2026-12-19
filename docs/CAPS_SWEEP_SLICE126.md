# Caps sweep — slice 126: the community/economy_jobs subgroup (2 violations)

## What this slice did

Slice 109 classified the 81 upward-import violations; slices 110–125
worked them down to **19**, all class (b). This slice resolves the
`community/economy_jobs.py` subgroup — both of its lines, against
two different targets (`agents.group_rhythm` and
`agents.routine_jobs`) — by pinning the composed importer module at
L5, the T1.6 shape (slice 116 stream pin, slice 117 finance pin,
slice 118 core_surfaces pin, slice 119 craft pin, slice 120 sync
pin, slice 121 federated_search pin, slice 122 power pin, slice 123
legal/tools + identity_standalone pins, slice 124 ta pin, slice 125
visuals_standalone pin). The violation count drops 19 → **17**. No
production file was changed: the fix is one pin adjudication in
`tests/test_layering.py` (plus one-number consequences in
`ARCHITECTURE.md`). No other debt group was touched (not the other
12 L4 → L5 lines, nor the 5 `cognition/surfaces.py` L3 → L5
boot-wiring items); `test_dynamic_imports_are_frozen` (6 dynamic
imports) is untouched.

Worktree `~/workspace/nomorals-2.0-gc-s126`, base `5874f54b` (slice
125 head), venv `~/.venv-s10` (verified `nomorals.__file__` is the
worktree copy on every probe). `TMPDIR=~/workspace/cap-sweep-scratch/s126/tmp`.

## Method

1. Re-ran the layering suite at base and regenerated the violations
   list from the test's own `scan_layering`
   (`~/workspace/cap-sweep-scratch/s126/upward_violations_before.txt`):
   **19 unique lines**. The 2 economy_jobs lines are at
   `community/economy_jobs.py:123` and
   `community/economy_jobs.py:39` — the same violations slice
   109/116 listed, line numbers confirmed at base (unchanged since
   slice 109; in particular `:39` is the `remove_job_by_name` leg
   slice 109 flagged).
2. Diagnosed every module in the subgroup with the test's own scan
   functions (`diagnose.py`, `diagnose.txt`): for each candidate
   module its static `nomorals` imports (with layers), its
   `max_imported`, and every static importer (with layer). Every
   leg of the decision below was checked against that table.
3. Decided the fix PER LINE, as the task required for this
   two-line subgroup — and found both legs are genuine
   composition, not mechanical reaches (see below), so one pin
   covers both lines. The split-decision question was asked and
   answered with evidence per line, not assumed. Slice 109's
   unify-first prescription for the `remove_job_by_name` leg was
   tested on its own evidence and does NOT hold (see below).
4. Simulated the pin in memory against the FULL violation list
   before editing (`simulate_all.py`, scenario A, the slice-112–125
   shape): 19 → 17, exactly the 2 economy_jobs lines removed, 0
   added. The target-down alternatives were simulated the same
   way (see below).
5. Implemented the pin, then proved behaviour unchanged with probes
   and before/after runs of the neighbour set and the touched
   module's own test file.

## The 2 lines

| # | Source (file:line at base) | Target | Imported names |
|---|---------------------------|--------|----------------|
| 1 | `community/economy_jobs.py:39` | `nomorals.agents.routine_jobs` | `cadence_from_env`, `ensure_routine_job`, `parse_cadence`, `remove_job_by_name` (top-level `from` statement, lines 39–42) |
| 2 | `community/economy_jobs.py:123` | `nomorals.agents.group_rhythm` | `_default_sender` (lazy import inside `run_economy_claim_tick_once`) |

Note on the shape: the two legs differ in kind — `:39` is a
top-level import of the routine-jobs registrar API, `:123` is a
lazy import of the rhythm tick's sender contract inside the tick
function. The test's scan walks the whole AST, so laziness does
not exempt the `:123` leg — and it should not: the layering rule
is about the dependency, not the import site. The pin states the
dependency's level either way.

## Per-line decisions, with evidence

### Line 1 (`:39`, routine_jobs registrar API) — PIN, genuine composition

`ensure_economy_claim_jobs` exists only to register the durable
economy-claim tick through the routine-jobs organ: cadence
resolution (`cadence_from_env` / `parse_cadence`), registration
(`ensure_routine_job`), and honest retirement on `0`/`off`
(`remove_job_by_name`). All four names are defined only in
`agents/routine_jobs.py` (`parse_cadence` `:127`,
`cadence_from_env` `:156`, `remove_job_by_name` `:181`,
`ensure_routine_job` `:200`) — the same-name `parse_cadence` in
`books/publish.py:79` and `triggers/saved_search.py:101` are
unrelated functions with different signatures, not a lower-layer
home. The probe drives the leg: with a fake scheduler,
`ensure_economy_claim_jobs` returns `created` (added 1), then
`spec="0"` returns `disabled` with `removed 1` and an empty job
list — proving the import, the cadence parse, the ensure, and the
remove all executed.

### Line 2 (`:123`, group_rhythm sender) — PIN, genuine composition

`run_economy_claim_tick_once` sends its batched nudge cards
through the group-rhythm tick's sender contract: when no `send`
is passed it builds one from the context gateway via
`_default_sender` — the module's own docstring calls it "the
registrar + tick, shaped like the group-rhythm clock" and the
tick's docstring states the `send` parameter IS "the rhythm
tick's contract". `_default_sender` is defined only in
`agents/group_rhythm.py:421` (tree-wide grep: no other module
defines it), and it IS the organ's gateway-sender entry point —
it resolves the gateway through `agents.notifier.resolve_gateway`
and wraps it in the `(platform, chat, text, *, buttons,
parse_mode)` closure the tick needs. There is no lower-layer home
for it. The probe drives the leg: with a context carrying a stub
gateway and NO `send`, the tick auto-claims the finished quest
and delivers exactly one batched card through the stub gateway
(card carries "Helpful Hands" and "/daily") — proving the lazy
import executed (an import failure would be swallowed by the
surrounding `contextlib.suppress` and leave `send` None, so the
card would never arrive).

### The split question — asked per line, answered the same way

This subgroup has two different targets, so a single pin was NOT
assumed honest for both: each leg was checked for a mechanical
reach (a lower-layer name reached through an L5 module) versus
genuine composition. The verdict is the same for both, on
different evidence: the registrar leg IS the module's first half
(it registers the tick through the organ's API), and the sender
leg IS the module's tick contract (it sends through the rhythm
organ's sender). Neither leg has a lower-layer home to re-point
at or move down to. One pin therefore honestly covers both lines
— a split fix would be two different spellings of the same wrong
move (see the chain simulations: every target-down variant fails
mechanically or on role).

### Slice 109's unify-first prescription — tested, does NOT hold

Slice 109 said: unify the two `remove_job_by_name` copies first,
then `economy_jobs.py:39` becomes a mechanical re-point. Both
halves of that prescription fail on the evidence:

1. **The copies cannot be honestly unified.** They differ in
   exactly one place — error handling around
   `scheduler.remove(job_id)`: `scheduler/ensure.py:180`
   calls it unguarded (a raising remove propagates), while
   `agents/routine_jobs.py:181` wraps it in
   `contextlib.suppress(Exception)` (a raising remove returns
   0). Unifying by making `routine_jobs` delegate to
   `ensure`'s version changes behaviour for `routine_jobs`
   callers (`community/economy_jobs`, `agents/channel_heartbeat`):
   a raising remove would now propagate out of
   `ensure_economy_claim_jobs` instead of returning the
   `disabled` dict. Unifying the other way changes behaviour
   for `ensure`'s callers (`agents/morning_pulse`,
   `agents/motivation`, `agents/partner/runtime` ×2,
   `memory/cadence`, `storage/parity`): a raising remove would
   now be silently swallowed instead of propagating. A
   behaviour-preserving "unification" would keep the suppress in
   `routine_jobs` as a wrapper around `ensure`'s call — i.e.
   the duplication remains, just reshaped. Per the task: do NOT
   unify.
2. **Even unified, the line would NOT become a mechanical
   re-point.** The scan attributes one violation per
   `ImportFrom` statement (`node.lineno` — see
   `imported_nomorals` in `tests/test_layering.py`), and the
   `:39` statement imports FOUR names from `routine_jobs`.
   Re-pointing `remove_job_by_name` alone to `scheduler.ensure`
   leaves the statement importing `cadence_from_env`,
   `ensure_routine_job`, and `parse_cadence` from `routine_jobs`
   — the line stays a violation. The re-point would need all
   four names moved down, i.e. moving the whole routine-jobs
   registrar API into the scheduler organ (and re-pointing
   `channel_heartbeat` too) — a redesign of the organ, not a
   mechanical re-point, and out of scope for this slice.

### The composer pin — `community/economy_jobs` → L5 (FIXED)

| Fact | Evidence |
|---|---|
| Role | Genuine L5 composition by role, not a mechanical reach: its own docstring calls it "the registrar + tick, shaped like the group-rhythm clock" — it registers the durable tick through the routine-jobs organ and runs the pass over the group-rhythm tick's sender contract, riding the economy organs (`community.group_economy`, `social.chat.group_surface`) themselves. Without that composition the tick has no registrar and no sender. |
| Own imports (`max_imported` 5) | `agents.routine_jobs` (L5, `:39`), `agents.group_rhythm` (L5, `:123`) — everything else is L4 (`social.chat.typography` `:81`/`:171`, `social.chat.base` `:110`, `social.chat.group_surface` `:118`, `community.group_economy` `:170`). |
| Static importers (`min_importer` 5) | Exactly two, both L5: `agents/partner/runtime.py:5699` (lazy import of `ensure_economy_claim_jobs` in the boot registrar) and `tools/autonomy.py:1155` (lazy import of `run_economy_claim_tick_once` in the `_economy_claim_tick_tool`). So 5 <= 5 <= 5. |
| Pin rule | 5 <= 5 <= 5 ✓ |
| Precedent | T1.6: `tools/stream` (slice 116), `finance/standalone` (slice 117), `tools/core_surfaces` (slice 118), `tools/craft` (slice 119), `tools/sync` (slice 120), `tools/federated_search` (slice 121), `tools/power` (slice 122), `legal/tools` + `tools/identity_standalone` (slice 123), `tools/ta` (slice 124), `tools/visuals_standalone` (slice 125) — agent-composed surfaces pinned at L5 in `MODULE_PINS`. The closest precedent is `tools/ta`: a tool surface composing two L5 targets from one module. |

### The target modules — diagnosed, not pinned

| Module | Own imports (`max_imported`) | Static importers (`min_importer`) | Verdict |
|---|---|---|---|
| `agents.routine_jobs` | 2 (`scheduler.ensure` L2, `:213` — the lazy import inside `ensure_routine_job`) | 4 (`community/economy_jobs` `:39`; plus `agents/channel_heartbeat` L5 `:37`) | **Mechanically pinnable at L4 (2 <= 4 <= 4) but rejected on role** (see below): it is the agents organ's routine-job registrar — agent policy (routine tool payloads, best-effort never-raises, local upsert fallback) over the scheduler's canonical upsert. Re-layering it as L4 foundation would let any layer import agent routine-job registration and misstates what it is (slice 120's lesson: mechanically clean yet role-rejected). It also fixes only the `:39` leg — the `:123` leg still needs the importer pin, so the chain buys nothing. |
| `agents.group_rhythm` | 5 (`scheduler.ensure` L2 `:57`, `agents.partner.command_claims` L5 `:131`, `agents.notifier` L5 `:428`, plus `social.chat.*` L4) | 4 (`community/economy_jobs` `:123`; plus `agents/channel_heartbeat` L5 `:272`, `agents/partner/runtime` L5 `:5432`, `agents/partner/runtime_group` L5 `:624`, `games/daily_quiz` L5 `:619`, `games/jobs` L5 `:66`, `tools/autonomy` L5 `:1054`) | **No pin works alone**: `max_imported` 5 > `min_importer` 4. It composes its own L5 organs (command_claims, notifier). |
| `agents` (package) | 5 (organ re-export surface) | — | Stays L5; the `:39`/`:123` lines attribute to the routine_jobs / group_rhythm submodules, not the package. |

## What was NOT done (tested, rejected)

All chain simulations were run against the full list before editing
(`simulate_all.py`, `simulate_all_out.txt` — one script, five
scenarios, each applied in memory on `MODULE_PINS` and reverted):

| Simulation | Result |
|---|---|
| A. Pin the importer → L5 (`community/economy_jobs`) | 19 → **17**: the 2 economy_jobs lines removed, **0 added** ✓ |
| B. Chain: the routine_jobs target → L4 | 19 → **18**: 1 removed, **0 added** — mechanically clean, but REJECTED ON ROLE (see the target table above): it re-layers the agents organ's registrar as foundation, and it fixes only the `:39` leg — the `:123` leg still needs the importer pin, so the chain buys nothing for the subgroup. (Slice 120's lesson, at single-leg scale.) |
| C. Chain: the group_rhythm target → L4 | 19 → **20**: 1 removed, **2 ADDED** — group_rhythm strands its own L5 imports: `agents.partner.command_claims` (`:131`), `agents.notifier` (`:428`). |
| D. Chain: group_rhythm + its L5 imports → L4 | 19 → **40**: 1 removed, **22 ADDED** — the chain strands the notifier organ: `agents.notifier` → `agents.alert_policy` (×12 lines), `agents.report_candidate` (×2), `agents.failures`, `agents.features`, `agents.partner.brain_dispatch`, `autonomy.interruption`, `agents.render`, `agents.partner.chat_modes`; plus `agents.partner.command_claims` → `agents.partner.reply_claims`. |
| E. Chain: both targets → L4 | 19 → **19**: 2 removed, **2 ADDED** — net zero (B's clean leg plus C's two stranded lines). |

- **Unify `remove_job_by_name`, then re-point `:39`.** Tested
  and rejected on both halves (see "Slice 109's unify-first
  prescription" above): unification changes behaviour for one
  side's callers either way, and even unified the line remains
  because three other names in the same statement still come
  from `routine_jobs`.
- **Move the consumed pieces down.** The `:39` names ARE the
  routine-jobs organ's registrar API (`parse_cadence`,
  `cadence_from_env`, `ensure_routine_job`,
  `remove_job_by_name`); the `:123` name IS the group-rhythm
  organ's gateway-sender entry point (`_default_sender`). There
  is no lower-layer home for any of them; moving them is moving
  the organs.
- **Re-point at a lower-layer home.** No lower-layer home exists
  for any name (tree-wide grep for each definition — see the
  per-line evidence).
- **Inject the sender into the tick.** Mechanically possible for
  the `:123` leg alone: the only production caller
  (`tools/autonomy`'s `_economy_claim_tick_tool`) already
  resolves the gateway itself (`resolve_gateway(_context)`) and
  could build the sender and pass `send=`. Rejected as
  incoherent churn: it would delete a documented fallback
  contract ("when absent it is built from the context gateway")
  and buys nothing — the `:39` leg independently forces the pin
  (or a routine-jobs redesign), and once the module is pinned
  L5 for `:39`, `:123` is covered by the same pin. The slice-112
  `frame=` precedent does not transfer: there the injection
  removed the ONLY violation; here it would remove neither the
  pin nor a violation.
- **Inject the registrar API into `ensure_economy_claim_jobs`.**
  Rejected: the registrar functions ARE the module's job —
  there is nothing below them to inject from, and the only
  production caller (`agents/partner/runtime`) calls the
  registrar itself; threading the four functions through the
  runtime would move the L5 import into the L5 runtime (no
  violation there, but the registrar would still be the
  module's face over the organ — a rename for the same outcome
  as one pin).
- **Split the module** (move the tick into a new L5 module,
  leaving the registrar at L4). Rejected as vacuous: the file
  is one registrar plus one tick over the same two organs — the
  tick and the registrar ARE the module's face over them; a
  split would be a rename for the same outcome as one pin.
- **Pin `community/economy_jobs` below L5.** Fails on its own
  imports (`max_imported` 5 via the two L5 legs).
- **Re-pin any other module.** No other pin was changed; the
  remaining 17 violations and the 6 frozen dynamic imports are
  untouched.

## What changed

| File | Change |
|---|---|
| `tests/test_layering.py` | 1 new pin + evidence comment (`nomorals.community.economy_jobs` → 5, in the T1.6 agent-composition block after `tools.visuals_standalone`); new `test_community_economy_jobs_composition_pin` (1 test, passes — see below). |
| `ARCHITECTURE.md` | `MODULE_PINS` count 141 → 142 (both mentions). |
| `docs/CAPS_SWEEP_SLICE126.md` | This doc. |

No production file was touched (`git status` shows only these two
files plus this doc). No shim, no duplication, no behaviour change.
`MODULE_PINS` goes 141 → 142 entries (verified by count, not just
by the doc number); `KNOWN_VIOLATIONS` stays 21 pairs;
`KNOWN_DYNAMIC_IMPORTS` untouched.

### The new test

`TestLayering.test_community_economy_jobs_composition_pin`
asserts the composition contract: the pin value
(`community.economy_jobs` 5, the `community` package still L4,
`agents.routine_jobs` still L5, `agents.group_rhythm` still L5,
and both static importers still L5 — `agents/partner/runtime`
and `tools/autonomy`), the module still statically imports both
targets (the pin re-layers the composer, it does not remove the
composition), and both legs still run through the same drive as
`tests/test_economy_claim_tick.py` (registrar: `created` then
`disabled` with `removed 1` on `spec="0"`; tick: with a context
gateway and no `send`, one auto-claim and exactly one batched
card delivered through the stub gateway, carrying "Helpful
Hands" and "/daily").

- **Fail-on-base verified**: the new test was run in a pristine
  base worktree at `5874f54b`
  (`~/workspace/cap-sweep-scratch/s126/base-wt`, the modified test
  file copied in with only the pin line removed) — it FAILS there
  at the layer assertion (`layer_of_dotted` returns 4, not 5:
  `AssertionError: 4 != 5`).
- **Two first-draft corrections, not code issues**: the draft
  passed a `str` path to `GroupStore`, which expects a `Path`
  (`AttributeError: 'str' object has no attribute 'exists'` at
  `group_surface.py:605`) — fixed by wrapping in `Path(...)`;
  and the draft's multi-line from-imports tripped ruff I001
  (import-block formatting) — fixed to ruff's suggested shape
  (one name per line with trailing comma; the `group_surface`
  import on one line). Ruff is back to the pre-existing 3 errors.

## Before / after

### `tests/test_layering.py` (20 tests → 21 tests)

| test | before (base `5874f54b`) | after |
|---|---|---|
| `test_no_upward_imports` | FAIL — 19 violations | FAIL — **17 violations** |
| `test_dynamic_imports_are_frozen` | FAIL (6 dynamic imports) | FAIL — identical 6 (untouched, separate item) |
| `test_community_economy_jobs_composition_pin` | — (new; FAILS on base) | **PASS** |
| other 18 tests | PASS | PASS |

Before: 18 passed / 2 failed. After: 19 passed / 2 failed. The
violation diff (sorted lists, before vs after) is exactly the 2
deleted economy_jobs lines —
`community/economy_jobs.py:39`, `community/economy_jobs.py:123`
— and nothing else. No new pair appears.
`test_no_upward_imports` still fails — the remaining 17 are
class-(b) debt, reported explicitly, not claimed passing.

### Neighbours (9 files, 233 tests → 234)

`test_layering.py`, `test_fix17_weaknesses.py`,
`test_slots_quickstart.py`, `test_agency_adapters_proactive.py`,
`test_agency_authority.py`, `test_batchb_registry_identity.py`,
`test_finance_standalone.py`, `test_wager_integrity.py`,
`test_world_prosperity.py`.

| | before | after |
|---|---|---|
| collected | 233 | 234 (+1 new test) |
| passed / failed / skipped | 229 / 3 / 1 | **230 / 3 / 1** |
| failures | `test_dynamic_imports_are_frozen`, `test_no_upward_imports`, `test_16_layering_green` | **identical names** |
| skipped | `test_9_boomplay_search_live` (live Boomplay search unavailable: http_403) | **identical** |

The +1 passed is the new test. The slots flake did **not**
reproduce in either run this slice (it failed in slice 116's and
slice 120's before-runs and passed alone at base), so no flake
proof was needed. No new failure was introduced.

### Own test files of the touched module (1 file)

`test_economy_claim_tick.py` (imports
`nomorals.community.economy_jobs`) — the only test file that
imports the module.

| | before | after |
|---|---|---|
| collected | 6 | 6 |
| passed / failed / skipped | 4 / 2 / 0 | **4 / 2 / 0 — identical** |

(A pin-only change touches no production code, so no behaviour
could have moved them; the identical 4/2/0 confirms it.) The 2
failures are **pre-existing at base**, proven to fail alone at
base too (same names, same assertions) — see the leftover below.
They are behaviour failures in the tick's nudge dedupe, not
layering, and not a slice effect.

### Probes (worktree copy verified on every probe)

Pin values after the fix (via the test's own `layer_of_dotted`):
`nomorals.community.economy_jobs` 5, `nomorals.community` 4,
`nomorals.agents.routine_jobs` 5, `nomorals.agents.group_rhythm`
5, `nomorals.agents.partner.runtime` 5,
`nomorals.tools.autonomy` 5. `MODULE_PINS`: 142.

Behaviour probes (all pass — the pin changes no production code,
so these confirm the seams still run):
- `ensure_economy_claim_jobs(fake scheduler)` → `created`,
  added 1; `spec="0"` → `disabled`, removed 1, jobs `[]`;
  `None` scheduler → `None` — the `:39` leg still runs.
- `run_economy_claim_tick_once(context=gateway ctx,
  surface=surface, now=NOW)` with no `send` → `auto_claimed 1`,
  `nudged_groups 1`, exactly 1 card through the stub gateway
  ("Helpful Hands", "/daily") — the `:123` leg still runs.
- Full probe script: `~/workspace/cap-sweep-scratch/s126/probes.py`
  (before/after outputs identical except the expected layer 4 →
  5 and `MODULE_PINS` 141 → 142).

### Ruff on touched files

- Before (base blob of `test_layering.py`): **3 errors** (the same
  pre-existing `SIM108` ×2 / `SIM102` ×1 slices 110–125 recorded).
- After: **3 errors, identical codes** (shifted line numbers only —
  the added comment/pin/test lines push them down; the one new
  I001 from the first draft of the test was fixed, see above).
- `ARCHITECTURE.md` is not ruffed.

## Boot check

`python -m nomorals doctor` in a fresh isolated `NM_HOME`
(`~/workspace/cap-sweep-scratch/s126/nm_home`), run from inside the
worktree with `PYTHONPATH` pointed at the worktree and
`TMPDIR=~/workspace/cap-sweep-scratch/s126/tmp`.

- Exit code: **0**, single attempt, ~252 s (~4.2 min), captured
  directly from the foreground run.
- Output: health report, no tracebacks or errors. Head lines:
  `NoMorals Core 0.1.0 profile=workstation`, database at the fresh
  home (`schema v0`, latest v96, 96 pending, read-only, 0 tables,
  integrity ok), `disk: 87.4GB free`.
- Notes (all informational, expected on a fresh home): no LLM
  provider configured, so Devon runs on the scripted mock provider;
  native libs (`libvecsim`, `libmlptrain`, `libbpe`, `libmemextract`)
  not built — pure-Python fallbacks.
- Section tallies: 14 ✓ / 8 ✗ — the same shape as slices 109–125.
  The 8 ✗ are all "not provisioned/installed on this machine yet —
  provisions on demand" items (php-web, temurin-jdk,
  ghidra-headless, unblob, binwalk, tshark, frida, gdb), not
  failures.
- Doctor is a health report, NOT a boot: it does not print
  "Devon: ready", and none is claimed here.
- Full log: `~/workspace/cap-sweep-scratch/s126/doctor.log`.

## Leftovers

### Remaining violations: 17 (all class (b), per slice 109)

`test_no_upward_imports` still fails; `test_dynamic_imports_are_frozen`
still fails with the identical 6 dynamic imports (a separate item,
untouched here). The `community/economy_jobs` subgroup is 2/2
closed. The remaining 12 L4 → L5 lines are all singletons (from
the after-list, measured — matches slice 125's grouping minus
this subgroup):

| Next subgroup | Lines | Shape |
|---|---|---|
| 12 singletons | 1 each | `social/chat/packs.py` (`games.onboarding`), `tools/codews.py`, `tools/commitments_standalone.py` (`tools.scheduling`), `tools/devon_os.py` (`os.snapshots`), `tools/health_standalone.py`, `tools/hub_server.py`, `tools/integrations.py` (`expose`), `tools/mesh.py`, `tools/models_provision.py`, `tools/offline.py`, `tools/shows.py` (`tools.autonomy`), `tools/travel.py` (`travel.control`) — each its own decision. |

Recommended next: any of the 12 singletons, one decision each —
the same per-line shape as this slice.

The 5 `cognition/surfaces.py` L3 → L5 items are untouched by this
slice and still need the boot-wiring decision (slice 113 leftovers).

### Pre-existing behaviour finding (out of scope, not layering)

`test_economy_claim_tick.py` has 2 failures at base, identical
before and after (proven failing alone at base too, same
assertions):
`test_quest_auto_claim_and_nudge_card_once`
(`second["nudged_groups"] == 1`, expected 0) and
`test_cap_blocked_quest_nudges_not_vanishes` (same shape). Root
cause, probed at base: `_period_key("welcome", now)` embeds the
raw timestamp (`welcome:1797508799`), so the cap stamp for a
cap-blocked welcome quest (`cap:quest:7:welcome_be_helpful:
welcome:1797508799`) never matches the next pass's key
(`...:welcome:1797508859`) — the cap-blocked welcome quest
re-nudges every pass instead of once per period. The daily/mining
stamps dedupe correctly (their period keys are stable). This is a
behaviour bug in the economy tick (`_period_key` in
`community/group_economy.py` / the cap-stamp keying in
`community/economy_jobs.py`), not a layering issue, and a
pin-only slice must not fix behaviour — left for a behaviour
slice.

### Other leftovers (unchanged, different cause)

- `test_dynamic_imports_are_frozen` — the same 6 dynamic imports as
  at base (`characters/store.py`, `finance/standalone.py`,
  `identity/service.py`, `media/synth_backend.py`, `tools/ta.py`,
  `visuals/standalone.py`). Not touched; a ratchet review of its own.
- `test_16_layering_green` (`test_fix17_weaknesses.py`) still fails:
  it runs `tests/test_layering.py` as a subprocess and expects it
  green; it goes green only when the remaining 17 class-(b)
  violations are repaired.
- `test_stale_numbers.py::test_test_and_line_counts_in_docs` fails
  at base too (README/SUITE_RUNTIME census stale — slice 112's side
  finding, proven pre-existing on a pristine base worktree).
  Re-deriving the census is a docs-census job of its own, not part
  of the economy_jobs pin — left for a census slice. (This
  slice's 1 new test widens the gap by 1, as slice 112's 1 new test
  did by 1.)

## Files changed

- `tests/test_layering.py` — 1 new pin + comments; new
  `test_community_economy_jobs_composition_pin`.
- `ARCHITECTURE.md` — `MODULE_PINS` count 141 → 142 (both mentions).
- `docs/CAPS_SWEEP_SLICE126.md` — this doc.
- Scratch (not committed): `~/workspace/cap-sweep-scratch/s126/` —
  `upward_violations_before.txt` (19, base),
  `upward_violations_after.txt` (17),
  `neighbours_before.txt` / `neighbours_before.xml` (233: 229/3/1),
  `neighbours_after.txt` / `neighbours_after.xml` (234: 230/3/1),
  `owntests_before.txt` / `owntests_before.xml` (6: 4/2/0),
  `owntests_after.txt` / `owntests_after.xml` (6: 4/2/0, identical),
  `owntests_alone_base.txt` (the 2 failures, run alone at base),
  `diagnose.py` / `diagnose.txt` (per-module import/importer tables),
  `simulate_all.py` / `simulate_all_out.txt` (pre-edit full-scan
  simulations: A pin economy_jobs 19 -> 17, 0 added; B
  routine_jobs alone 19 -> 18, 0 added, role-rejected; C
  group_rhythm alone 19 -> 20, +2; D group_rhythm chain 19 -> 40,
  +22; E both targets 19 -> 19, +2),
  `dump_violations.py`, `probes.py` / `probes_out.txt` /
  `probes_after.txt`,
  `ruff_before.txt` / `ruff_after.txt`, `newtest.txt`,
  `newtest_base.txt` (fail-on-base proof),
  `test_layering_base.py` (base blob for the ruff before-count),
  `layering_before.txt` / `layering_before.xml` (20 tests: 18/2),
  `layering_after.txt` / `layering_after.xml` (21 tests: 19/2),
  `doctor.log`, `nm_home/` (fresh doctor home), `base-wt/`
  (pristine-base worktree at `5874f54b` used for the fail-on-base
  check of the new test).
