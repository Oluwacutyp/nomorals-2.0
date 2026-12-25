# Scheduling parity ledger — Echelon Wave 5

What the Wave 5 consolidation found, what it changed, and what is
proven where. Base: `a024911` (Devon main). Proof suites:
`tests/test_cron_proof.py` (engine vs independent oracles) and
`tests/test_scheduler_facade_parity.py` (facade vs incumbents on
twin stores).

## Survey truth

* **One real cron engine already existed**: `recurrence.py`
  (`CronSpec` / `next_cron` / `prev_cron` / `RRule`). Every surface
  delegates to it — the user-facing `CronParser`
  (`scheduler.py`), the agents scheduler's `parse_schedule_spec`,
  and the unified scheduler's `_cron_next`. No second next-fire
  implementation was hiding in the in-scope surfaces (one out-of-scope
  exception below).
* **The facade existed but had zero production consumers** (only a
  skiplist test referenced it), and its docstring overstated it:
  `parse_schedule_spec` was described as a passthrough to the agent
  parser while the code ran a local minimal parser with divergent
  result shapes. The Wave 5 work made the docstring true: the full
  parser is injectable (`spec_parser=`), the agent scheduler is
  injectable (`agent_scheduler=`) with its policy surface delegated,
  and the divergence is pinned by tests instead of prose.
* **The unverified part was the proof standard**, as scoped: there
  was no exhaustive cron suite. There is now (two independent
  oracles, grammar sweep, DST battery, leap/month-end battery).

## Engine defects found by probing the pristine base — all fixed

1. **Leap horizon**: `next_cron` searched at most ~366 days, so
   `0 0 29 2 *` raised "never matches within a year" even though it
   fires (2028, and 2104 across the non-leap year 2100). Search is
   now day-granular over 2930 days — the proven maximum gap for any
   satisfiable 5-field expression (Feb 29 across a non-leap century:
   2096 → 2104 = 2922 days) — so exhaustion means *impossible*, and
   impossible expressions raise the dedicated
   `CronNeverMatchesError` instead of sharing a message with the
   merely-far-away.
2. **Silent timezone fallback**: an unknown zone was ignored and the
   job computed in UTC. Unknown zones now raise `CronTimezoneError`
   (message mirrors the incumbent `unknown timezone: {name!r}`) from
   `next_cron` / `prev_cron` / `validate_cron`, and the user-facing
   `_validate_tz` raises the same type.
3. **DST gap phantom**: in the spring-forward gap the engine
   returned an instant whose wall time did not satisfy the
   expression. Gap wall times are now skipped — no firing that day.
4. **DST overlap past-instant**: after a pivot inside the second
   pass of a fall-back overlap, the engine returned the *first*
   occurrence — an instant in the past. Overlap semantics are now:
   first occurrence, unless the pivot already sits between the two
   occurrences, in which case the second is next (and `prev_cron`
   mirrors it). The returned instant localized always satisfies the
   expression (pinned as an invariant across the proof suite).
5. **Grammar gaps vs the module's own documented grammar**:
   `*/n` steps were refused in the day-of-month / day-of-week
   fields, and `a/n` was silently read as `{a}` instead of Vixie
   `a..max step n`. Both now follow classic cron.

Schedule-time honesty: `validate_cron` (parse + zone + proof
search) is called at construction/schedule time by
`UnifiedJob.__post_init__` (cron recurrences), the user-facing
`Scheduler.schedule_cron` and its reschedule path, and the facade
passthrough — garbage, impossible, and bad-zone expressions are
refused by name before a job exists.

## Facade consolidation status

| Surface | Status | Evidence |
|---|---|---|
| Recurrence engine delegation | All in-scope surfaces delegate to `recurrence.py` | imports + `test_cron_proof.py` |
| `parse_spec` parity (injected full parser) | Exact, incl. identical refusals | `ParseSpecParityTests` corpus (19 specs) |
| `parse_spec` uninjected | Documented minimal subset; missing agent scheduler raises by name | `ParseSpecParityTests.test_uninjected_*` |
| Agent jobs via facade | add outcomes, stored fields, policy validation identical | `AgentJobParityTests` |
| Missed-fire policies `fire_now` / `skip` / `next_only` | Identical outcomes on twin DBs | `AgentJobParityTests.test_missed_fire_outcomes_agree` |
| Overlap policy | Round-trips identically via facade `add` (agent surface) | `AgentJobParityTests` (`pol` case + validation) |
| Unified jobs via facade | First `next_run` exact; missed verdicts `catch_up_once` / `skip` / `backfill` exact (jitter pinned 0) | `UnifiedParityTests` |
| Cron refusal via facade | `CronNeverMatchesError` / `CronTimezoneError` propagate | `CronHonestyTests` |

Nothing was deleted. Incumbents keep their own APIs; the facade
fronts them in place.

## Ranked gaps carried (not fixed here)

1. **CLOSED (Wave 5 follow-up) — `nomorals/storage/queue.py`'s
   divergent sixth cron engine is retired.** It had its own
   `parse_cron` / `next_cron_fire` with AND semantics for dom+dow
   (classic cron is OR), local-time only, its own minute-stepping,
   and a silent `or 0.0` fallback when no firing was found. Queue's
   cron surface now delegates to `recurrence.py`: `parse_cron`
   returns the canonical `CronSpec`, `next_cron_fire` /
   `schedule_recurring` / `tick_recurring` take an explicit
   `timezone` (IANA name; the empty default keeps the caller's
   system-local footing, never a silent UTC), `schedule_recurring`
   proves schedulability at registration via `validate_cron`, and
   never-matching expressions raise `CronNeverMatchesError` by name
   instead of being stored dead. `tick_recurring` heals legacy rows
   in place (schema unchanged): dead-zero rows are recomputed or
   reported by name in the failure ledger; AND-computed next fires
   are tightened to the canonical OR value. The layer cost is one
   pin: `nomorals.scheduler.recurrence` is pinned at L2 in
   `tests/test_layering.py` (a stdlib-only leaf; the pin rule
   0 ≤ 2 ≤ 2 holds once storage.queue imports it). Survey facts:
   the recurring surface had no production callers (only tests),
   and no persisted database on the build host holds a
   `recurring_jobs` row — the EC2 store, if any, is covered by the
   tick-time healing. Proof: `tests/test_queue_cron_parity.py`
   (corpus parity vs the canonical engine, delta pins, healing
   tests) + the updated sweep pins.
2. **Two classes named `UnifiedScheduler`** — `scheduler/
   unified_scheduler.py` (the facade's backend) and
   `autonomy/unified.py` (organ ticks / missions). Name collision
   only; no shared state. Renaming is a wider refactor than this
   wave's surface.
3. **Dead code**: `agents/scheduler.py::_parse_cron_field` has no
   callers (definition site only). Left in place per the
   never-delete rule; flagged here.
4. **`UnifiedJob.from_dict` silently drops unknown keys** — normal
   schema filtering for a machine store, recorded for visibility;
   behaviour unchanged.

## Markdown-store invariant

The Wave 5 plan row mentions the markdown-store unknown-lines
invariant "where applicable". It is **not applicable**: every
scheduling store here is JSON (`UnifiedScheduler`) or SQLite
(user-facing and agents schedulers). No markdown-backed schedule
store exists, so there is nothing to preserve unknown lines in.

## Verification status

* Proven in tests (this wave): engine next/prev vs two independent
  oracles across the grammar sweep, DST transitions for
  America/Denver + Australia/Lord Howe (30-minute shift) +
  Africa/Lagos anchor, leap/month-end edges, named refusals;
  facade parity on twin stores for all rows above; the incumbent
  scheduler neighbourhood suite passes unchanged against the
  pristine-base baseline.
* Not verified live: EC2 behaviour after the owner's pull — as with
  every wave, "shipped" means pushed + verified on the remote;
  "live" waits for the pull + restart.

## Wave 15 C — legacy live-row migration proof + deletion checklist

Base `60e0ce67`. Scope: `scheduler/migration.py`,
`scheduler/recurrence.py`, this ledger,
`tests/test_wave15_legacy_migration.py`. Legacy
`scheduler/scheduler.py` (4,628 lines) was **not** deleted and not
edited: proof is complete for the migration path, but deletion
gates below are not all clear, and several live outside this
worker's edit scope. It stays frozen/deprecated until they clear.

### What the old migration silently lost (found by audit, now fixed)

1. **RRULE rows migrated as bogus cron** — `metadata.recurrence=
   "rrule"` rows store RRULE text in `cron_jobs.cron_expr`; the old
   code emitted `cron FREQ=...`, which the canonical engine refuses.
   Now emitted as `rrule <canonical body>`; re-anchoring at
   migration time is a named caveat, `max_runs` remaining becomes
   `COUNT=` when the rule has none.
2. **Crash recovery was a permanent false conflict** — `list_jobs()`
   hides payloads, so a job created by a run that died before
   marking the legacy row compared payload-unknown vs wanted and
   reported a name conflict forever. Payload is now verified against
   `schedule_jobs` in the same DB; one-shot specs compare by instant
   (stored float vs declared `at <iso>` could never text-match).
3. **`skip_dates` / `jitter_s` dropped without a caveat** — now
   `blackout_dates` / `start_jitter_s` (per-firing vs start jitter
   named as a caveat).
4. **Past-due one-shots/reminders refused** by canonical
   `at`-in-the-past — now fire immediately under `fire_now`
   (original due in journal), or `missed_skip` unmigrated under
   `skip`/stale semantics. Overdue cron firings owed under
   `fire_now` become a deterministic catch-up one-shot.
5. **Nag reminders collapsed to one firing** — now expanded to
   deterministic one-shots (cap 100, remainder caveated + journaled;
   ack-not-cancelling named). Quiet-hours on one-shots/reminders is
   honoured exactly by shifting to the window end; recurring
   quiet-hours remains a named caveat.
6. **Corrupt parameters/metadata read as `{}`** — now
   `corrupt_row` unmigrated with the original preserved.
   Reminder rows with a non-`send_reminder` closure action were
   silently turned into message jobs — now closure-classified.
   `max_runs` with one run left converts losslessly to a one-shot;
   exhausted rows are `exhausted`, not resurrected.

### Exactly-once, journal, rollback, reconcile

Deterministic names + registrar upsert + ledger PK + legacy mark in
the same transaction as the journal entry + single-writer lock
(fresh lock: run moves nothing, every row `migration_locked`;
stale >900s: stolen — never blocks forever). Every outcome lands in
`scheduler_migration_journal` (run id, original status, full joined
row snapshot, canonical jobs created, caveats).
`rollback_legacy_migration` removes only jobs the run created
(`already` jobs survive), restores original statuses, deletes
ledger rows, refuses owner-diverged jobs unless `force=True`, and
is idempotent. Dry-run writes nothing — no jobs, marks, or
journal/lock/ledger tables. Every result reconciles:
`live == migrated + already + unmigrated` (`counts.reconciled`),
terminal + previously-migrated counted separately.

Proof (`tests/test_wave15_legacy_migration.py`, 13 tests): an
18-live-row census (8 migrated incl. cron/RRULE/paused+blackout/
max_runs-1/overdue-catch-up/nag-expansion/past-due, 10 unmigrated
across 9 classes, 1 terminal, 1 previously migrated) reconciles,
re-run is a no-op with identical canonical name set; crash-recovery,
conflict, same-text reminders, lock held/stale, paused-without-
disable, rollback + diverged-refusal + force, quiet-shift exactness,
deletion gates fail-closed. Adjacent: `test_scheduler_unification`
+ `test_scheduler_facade_parity` green (26 tests).

### Unmigratable classes (honest remainder)

`event_hook_no_timed_twin` (data-arrival firing; no generic
`event_type` -> trigger-source mapping — conditions/cooldown/
max_triggers journaled), `closure_action_no_tool_twin` (handler
state was in-process, not in the row), `in_flight_or_quarantined`,
`unknown_status`, `unknown_kind`, `corrupt_row`,
`missing_schedule`, `invalid_schedule`, `invalid_timezone`,
`exhausted`, `missed_skip`, `name_conflict`, `canonical_refused`,
`paused_preservation_failed`, `migration_locked`, `row_error`.
Caveat-only losses: recurring quiet-hours, `max_runs` >1 remaining
(cron), `goal_id`, nag ack, RRULE re-anchor, per-firing jitter,
timeout semantics, `pause_on_failure`, run history staying in
`task_runs`. All preserved in journal snapshots; originals of
unmigrated rows are untouched in place.

### Recurrence: one parser truth

The canonical engine has **no** cron/RRULE parser of its own:
`agents/scheduler.py` imports `CronSpec` / `next_cron` /
`parse_rrule` from `scheduler/recurrence.py` (identity pinned by
test: `agent_mod.CronSpec is recurrence.CronSpec`); its
`parse_schedule_spec` only splits prefixes. Legacy `CronParser`,
unified view store, facade and `storage.queue` likewise delegate
here, so delegation runs into `recurrence.py` — importing agents
from it would cycle and break the L2 pin. Added semantic identity:
`CronSpec.semantic_key/__eq__/__hash__`,
`cron_expressions_equivalent` (MON==1, JAN==1, @daily, */15 list,
full-range dom — without crossing dom/dow OR semantics:
`1-31 + MON` != `* + MON`), `canonical_rrule_expression` /
`rrule_expressions_equivalent`. Residual duplicate:
`agents/scheduler.py::_parse_cron_field` is dead code (no callers,
flagged in Wave 5, still present) — deletion is that file's owner.

### Deletion checklist for `scheduler/scheduler.py` (evidence 2026-12-22)

Audit: **0** production import sites under `nomorals/` (only lazy
package exports in `scheduler/__init__.py` + docstring/string
mentions); **16** test files import it directly (3 import
`CronParser`: `test_gapfix_crontab_c10`, `test_scheduler_section_b`,
`test_scheduler_sweep`).

- [x] Live-row migration proof complete (above); boot + CLI
      `nm schedule migrate [--dry-run]` wired; rollback available.
- [x] Zero production construction/import of the legacy engine.
- [ ] Retire/rewrite the 16 legacy test files against
      canonical/facade; relocate or retire the `CronParser`
      surface (its parse/next already delegate to `recurrence.py`,
      so relocation is a shim move, not a rewrite).
- [ ] Remove injected-legacy seams: `marketing/jobs.py`
      (`schedule_cron` shape), `triggers/engine.py`
      (`register_action` + `schedule_cron` for injected
      legacy-shaped schedulers), and the `hasattr(register_action)`
      compat branches (shorts/content-pipeline/voice/travel/
      saved-search/drafts installers) once no caller can inject
      the legacy engine.
- [ ] Remove lazy exports (`Scheduler`/`CronJob`/`Reminder`/
      `EventHook`/`ScheduledTask`) from `scheduler/__init__.py`
      and the department census strings naming the module.
- [ ] Per owner machine: `legacy_store_status` live_rows == 0, or
      every remaining row migrated / explicitly accepted as
      unmigratable by class (journal is the evidence).
      `migration.deletion_readiness(db, production_imports=0,
      test_imports=N)` is fail-closed until each gate is proven.
- [ ] Then delete `scheduler/scheduler.py` + its tables' DDL
      ownership; keep `migration.py` + journal/ledger tables until
      every store's legacy rows are proven gone (migration source
      must outlive the engine it drains).

## Wave 16 B — legacy test retirement + seam removal (2026-12-23)

Base `a8fe1d6d`. The legacy engine was **not deleted**: one gate
remains (below). Everything else on the Wave 15 checklist cleared.

### Relocated surfaces (canonical homes)

* `CronParser` → `scheduler/recurrence.py` (delegates to `CronSpec` /
  `next_cron`, as before).
* `evaluate_conditions` / `CONDITION_OPS` → new
  `scheduler/conditions.py` (triggers is L5, scheduler L4 — no upward
  import; operators, dotted paths, `$or/$and/$not`, fail-closed).
* Quiet-hours / presentation (`parse_quiet_hours`, `quiet_shift`,
  `ts_date`, `fmt_next`) → new `scheduler/quiet.py`, preserving the
  failure-ledger site names (`scheduler.quiet_shift_zone` etc.).
  `migration.py` now uses the one implementation
  (`bad_zone="none"`: a bad zone never shifts a real firing by
  server-local math).
* Lazy package exports of the legacy engine removed;
  `nomorals.scheduler.Scheduler` raises `AttributeError`. Canonical
  `CronParser` / `evaluate_conditions` / `quiet_shift` export instead.
* The legacy module re-exports the relocated names and stays only as
  migration source until live rows are proven gone everywhere.

### 16 test files migrated

All 16 legacy-importing test files now prove their semantics on the
canonical engine / facade / recurrence / conditions / quiet, or —
for retired-only semantics (nag, quiet-hours suppression, event
hooks, pause-on-failure, snooze verb, listener callbacks) — at the
migration boundary (`tests/test_wave16_legacy_retirement.py`:
expanded / shifted / caveated / unmigrated-with-class, never silent).
`test_scheduler_unification.py` seeds legacy rows raw (DDL + INSERT),
modeled on the Wave 15 proof. AST census in the Wave 16 test pins
**zero production imports and zero test imports** of
`nomorals.scheduler.scheduler`.

Canonical root-cause fixes the rewrites exposed:

* Tick-stall watchdog ported to the canonical engine (detection
  only, one report per episode, `scheduler.tick_stall`, health
  `tick_job`/`tick_age_s`/`tick_stall_s`;
  `NM_SCHEDULER_TICK_STALL_S`, legacy env honoured).
* Abandoned ≠ failed completed: a timed-out run no longer burns the
  retry streak, and an abandoned one-shot is owed a refire instead
  of being consumed dead (ghost gate defers while the worker lives).
* Claim-lease renewal cadence: watchdog slice is bounded by the
  renewal interval (a 5s slice let sub-second stale horizons lapse).
* `add()` first firing never lands on a blackout day (next_run no
  longer lies; previously only the tick skipped it).
* Canonical `add`/`ensure_job`/`update_job` raise the named
  `CronTimezoneError` (a `ValueError`) for bad zones.
* Saved-search registrar honours `NM_TRIGGER_WATCH_CHECK_CRON` on
  the canonical path (previously only the legacy branch read it);
  weekly-content installer preserves `niche`/`cron` in the job.
* Marketing/travel registrars survive a `list_jobs` failure and
  still register (recorded), as the legacy branches did.

### Injected seams: canonical only

Every dual-shape registrar/installer now delegates to the canonical
path and refuses a non-canonical scheduler honestly (return
`False`/empty/refused status, never a duplicate on the retired
store): email triage, redteam, finance alerts, marketing jobs,
legal jobs/portfolio/regulatory, community events, saved search
(+ `register_saved_search` handler seam), travel price watch,
presence heartbeat, shorts publisher, weekly content, evergreen,
draft `schedule_post` (arm-before-state preserved), workspace inbox
reminders (canonical built over the inbox DB), and the triggers
engine (injected non-canonical scheduler replaced by the canonical
engine over the same DB; legacy wiring/wake-up branches removed).
Seam census pinned in the Wave 16 test over the 18 named files:
no `register_action` / `schedule_cron` / `schedule_once` /
`list_cron_jobs` / `create_reminder` / `create_event_hook`
attribute references. Remaining production mentions are docstrings
recording the retirement, the planner's own `register_action`, and
CLI/partner `_schedule_cron` command handlers (canonical).

### Deletion checklist — updated

- [x] Live-row migration proof; boot + CLI migrate; rollback.
- [x] Zero production construction/import of the legacy engine.
- [x] 16 legacy test files retired/rewritten; `CronParser`,
      conditions, quiet-hours relocated to canonical homes.
- [x] Injected-legacy seams removed (above).
- [x] Lazy exports removed; department census/verdict updated
      (one blocker remains).
- [ ] **Per owner machine: `legacy_store_status` live_rows == 0, or
      every remaining row migrated / explicitly accepted as
      unmigratable.** No evidence in this wave covers owner
      machines; `deletion_readiness(None, production_imports=0,
      test_imports=0)` stays fail-closed. This is the only gate.
      Proof verb (wave 20): `nm schedule legacy-gate
      scan|proof|verify` per machine. Gate scope (wave 81):
      `$NM_HOME/data` databases **plus the configured storage
      path** (`NM_DB_PATH` > `.env` > `config.toml`
      `storage.path`) when custom; missing custom path /
      unreadable config blocks by name. Scanner
      `wave81-1` (pre-wave-81 proofs verify with a version-drift
      warning and re-scan under current scope).
- [ ] Then delete `scheduler/scheduler.py`; keep `migration.py` +
      journal/ledger until every store is proven drained.
