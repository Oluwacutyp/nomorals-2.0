# Scheduler

## Architecture — three engines, one facade, one canonical executor

| Engine | Module | Store | Role |
|---|---|---|---|
| **Agent scheduler (canonical executor)** | `nomorals/agents/scheduler.py` | `schedule_jobs` + `schedule_runs` (SQLite) | Owns the tick loop, atomic firing claim, minimal tool grants, dependencies, blackouts, missed-fire/overlap/retry policies. **All surfaces below drive this engine.** Boot registrars register here (~95 jobs). |
| User scheduler | `nomorals/scheduler/scheduler.py` | `scheduled_tasks`/`reminders`/`cron_jobs` | Async cron/reminders/event-hooks backend (pause/resume/revive/preview native). Configurable backend, not the boot executor. |
| Unified scheduler | `nomorals/scheduler/unified_scheduler.py` | JSON store | Cron/interval/mission/organ-tick timing views; consolidation target for views. |

`nomorals/scheduler/facade.py` (`SchedulerFacade`) fronts all three
without re-implementing semantics: `add_job/list_jobs/due_jobs/…`
delegate to the selected backend (`unified` default, `agent`, `user`),
`add_agent_job/list_agent_jobs/explain_agent_job/preview_agent_job/
update_agent_job/pause_agent_job/resume_agent_job/revive_agent_job/…`
delegate to the canonical agent scheduler. `nomorals/missions/runner`
(mission execution) and `nomorals/autonomy/idle` are adjacent systems
the facade exposes, not schedulers.

Shared surface grammar/rendering lives in
`nomorals/agents/scheduler_surfaces.py` so chat, CLI and brain tools
cannot drift.

## Guarantees

- **At-least-once firing** with an atomic CAS firing claim
  (`firing_claim` token + timestamp): exactly one driver wins a due
  slot; a claim older than `NM_SCHEDULER_CLAIM_STALE_S` (default 300s,
  0 = never stale) may be stolen by the next tick. Completion is
  fenced — a fenced-out run never pages or overwrites the winner.
- **Attempts are recorded**: every firing writes a `schedule_runs`
  row (`ran|skipped|missed|interrupted`, trigger source, seconds,
  result). Crash-interrupted attempts are marked, never lost.
  Retention per job: `NM_SCHEDULER_RUN_HISTORY_LIMIT` (default 200,
  0 = unlimited).
- **Retries** per job (`max_retries`, `retry_delay`, backoff
  constant|linear|exponential, jitter, `retry_floor`); failure paging
  per `alert_on` (below) through the Notifier — the same delivery
  queue `/notify` shows, with dead-lettering and `revive dead`.
- **Idempotent registration**: re-adding an identical job returns the
  existing row; `on_reregister=update|keep|error` (default update)
  decides policy refresh. Registrars are idempotent by name.
- **Registrar upsert (`ensure_job`)**: boot registrars call
  `Scheduler.ensure_job(name, spec, payload_kind, payload, **policies)`
  (duck-typed twin `nomorals/scheduler/ensure.py:ensure_job` for
  low-layer registrars) → `created|updated|unchanged`. Spec
  equivalence is canonical (kind+detail+tz parsed both sides):
  `every 5m` == stored `300` == formatted `every 300s`,
  `daily 09:00` == `09:00`, `0 3 * * *` == `cron 0 3 * * *`.
  Unchanged spec never touches `next_run` phase, history or
  `retry_count`; changed spec/payload/policy updates the same row
  in place. User state (`enabled`, `routine`, `blackout_dates`,
  `overlap_policy`) survives boots unless the registrar explicitly
  owns it via `owned_fields={...}` (`preserve_fields` subtracts);
  non-owned policies apply at creation only. Name-only registrars
  reconcile cadence through the same API — code cadence changes
  land without destroying owner edits.
- **Minimal grants**: a scheduled tool job fires with exactly the
  capability its tool declares (`tool_grant_mode=minimal`, default;
  `all` is the explicit unsafe opt-in). Routine jobs satisfy the
  confirmation gate per the registry routine modes
  (scoped|allowlist|token|confirm|unlimited).

## Abandonment doctrine

No job is abandoned merely for running past a fixed timeout — jobs
run and finish.  The agent scheduler's `run_timeout_s` is a *silence
window*: the deadline extends only when the job's reported progress
value advances (a heartbeat is aliveness, not progress).  The user
scheduler (cron/reminders/one-time/hooks) has **no default
wall-clock cap**; only an explicit per-job `timeout_s` bounds a run.
When the system does give up on a run, the record says **abandoned**,
never **failed** — the job didn't fail — and abandonment never
increments the failure streak, never pauses, and never dead-letters:
cron advances on its own clock, reminders/one-time tasks are owed a
refire.  Database writes go directly through the database agent
(no write queue).

## Job policies (all configurable; no hard caps)

Set at `add`, editable later via `update`. Defaults in **bold**.

| Policy | Options | Meaning |
|---|---|---|
| spec | `at <ts>` · `in <n> <unit>` · `every <interval>` · `daily HH:MM [tz]` · `22:00` · `cron <5-field>` · `rrule FREQ=…` | when it fires |
| payload | `message <text>` · `tool <name> <json>` · `command <cmd>` | what runs |
| `timezone` | IANA name | wall-clock zone for daily/cron/rrule |
| `missed_fire_policy` | **fire_now** · skip · next_only | stale firing fate (grace `NM_SCHEDULER_MISSED_GRACE_S`, default 300s) |
| `overlap_policy` | **concurrent** · skip · queue | due while previous run active |
| `max_retries` / `retry_delay` / `backoff` | int / secs / **exponential**·linear·constant | retry shape (`backoff_max_s` 0 = no cap) |
| `alert_on` | **exhaustion** · first · every · never | failure paging |
| `depends_on` + `depends_policy` | job refs; **all_ok**·any_ok·latest_ok (+`depends_freshness_s`, 0 = no window) | dependency gate on real run rows |
| `blackout_dates` | comma `YYYY-MM-DD` | exclusion calendar (`blackout_oneshot` **defer**·disable) |
| `enable_missed` | **recompute** · fire_now · missed_policy | enabling/resuming a stale job |
| `dst_gap` | **skip** · shift_forward | daily time inside spring-forward gap |
| `rrule_month_end` | **clamp** · skip | Jan-31 monthly rule in February |
| `run_timeout_s` | secs, **0 = engine wall default** | silence window per run |
| `heavy` / `weight` | bool / float | defer (never drop) under resource pressure |
| `routine` | bool, **off** | quiet on success; failures still surface |
| `detached` | bool | long runs off the pool (`NM_SCHEDULER_DETACHED_CAP`; profile default termux 2 / laptop 4 / workstation 8, excess defers with retry, explicit 0 = unlimited) |

## Surfaces

### Chat — `/schedule` (owner-only; buttons + Home, commands copyable)

```
/schedule list [page|all] [per n] [enabled|disabled|failed|overdue|routine|heavy] [filter]
/schedule status [name]
/schedule health
/schedule add <name|"spaced name"|name=spaced> <when> <message|tool|command> <...> [tz …] [retry n] [missed …] [overlap …] [routine]
/schedule explain <name>
/schedule preview <name> [n]
/schedule runs <name> [n]
/schedule update <name> key=value …        (spec=… last; aliases tz/retry/missed/overlap/timeout/depends/blackout)
/schedule pause <name>
/schedule resume <name> [recompute|fire_now|missed_policy]
/schedule enable <name>
/schedule disable <name>
/schedule revive <name> [now]
/schedule revive dead
/schedule run <name> [consume]
/schedule rm <name>
/schedule routine <name> <on|off>
/schedule cron <expr> [tz <IANA>] [n <k>]
```

`list` shows matched/total and page x/y, prev/next commands+buttons,
and one Explain button per displayed job. `health` names
failing/overdue/dead jobs and stuck claims with a copyable fix
command each. `explain` answers why a job isn't firing (disabled,
dependency, blackout, claim, overdue, retrying, last failure).

### CLI — `nm schedule` (parity; `--json` on read verbs)

Same verbs: `list [page|all] [per n] [state] [filter]`, `status
[name]`, `health`, `explain`, `preview`, `runs [n]`, `update
key=value…`, `pause|resume`, `revive <name|dead>`, `add`, `rm`,
`enable|disable`, `routine`, `run`, `cron`. Add `--json` to
list/status/health/explain/preview/runs/update/cron.

### Brain tools — Devon schedules her own jobs

Reads (`sched.read` — readonly/critic/owner/orchestrator):
`schedule_list`, `schedule_health`, `schedule_runs`,
`schedule_explain`, `schedule_preview`, `reminder_list`.
Writes (`sched.write` — owner/orchestrator only; creating a command
job is exec-adjacent): `schedule_add`, `schedule_cancel`,
`schedule_pause`, `schedule_resume`, `schedule_run_now`,
`schedule_update`, `schedule_revive`, `reminder_create`,
`reminder_complete`, `reminder_snooze`. Reminders are message jobs
named `reminder: …` on the canonical engine — one store, no parallel
reminder system. Scheduler-internal ticks: `__email_triage_tick__`,
`__redteam_tick__` (plus the existing `__snapshot_prune_tick__` etc.
in `tools/autonomy.py`).

## Thread / memory bounds (OOM supervision, not capability caps)

Payload threads ≤ `max_concurrent`, live abandoned ≤
`max_concurrent`, detached threads ≤ the profile detached cap
(atomic reservation; excess defers with retry, never drops), one
dispatch pool at a time with a `2 × max_concurrent` futures window
(concurrent tick/catch-up/manual callers queue for the pool), and
due rows page through tick/catch-up in `NM_SCHEDULER_DUE_BATCH`
keyset batches in both engines (the user engine filters one-time
`run_at` in SQL — future tasks are never materialized). In-memory
registries (abandoned, deferrals, overlap records, listeners,
alert-once pairs) prune on completion/delete. Every bound defers
or pages work; explicit 0 lifts it where documented.

## Config knobs

Settings (`scheduler:` section, boot): `enabled`, `tick_seconds`
(60), `max_concurrent` (2), `wall_seconds` (300),
`tool_grant_mode` (`minimal` default | `all`), `interval_hours`
(6 — drives the improvement-tick cadence; formerly a dead knob,
now wired; `autonomy.interval_hours` drives the cognitive loop).
`enabled=0` (or `NM_SCHEDULER_ENABLED=0`) registers jobs but fires
nothing — boot logs a warning, `/schedule` replies and CLI add
carry the disabled note, and `health` is `ok=False` with reason.
An unstarted scheduler (CLI / on-demand build) distinguishes
this-process state from the daemon via the persisted heartbeat
(`scheduler_meta.last_tick_at/pid`, written every tick): health
and replies say whether a live runtime is ticking against the DB.
Routine authority is editable via update:
`routine_mode=scoped|allowlist|token|confirm|unlimited`,
`path_scope=/a,/b`, `routine_ttl=<s>` (0=unlimited),
`routine_max_uses=<n>` (0=unlimited). Mining session is
`routine=True` by default (`NM_MINING_ROUTINE=0` to opt out).

Env (win over settings/ctor defaults; 0 = unlimited/no floor where
meaningful):

| Env | Default | Meaning |
|---|---|---|
| `NM_SCHEDULER_ENABLED` | settings | 0 = register but never fire (surfaced) |
| `NM_SCHEDULER_TOOL_GRANT_MODE` | settings/`minimal` | minimal grants vs `all` |
| `NM_MINING_ROUTINE` | 1 | mining-session routine flag |
| `NM_SCHEDULER_TICK_S` | settings | tick loop period |
| `NM_SCHEDULER_MAX_CONCURRENT` | settings | worker pool size |
| `NM_SCHEDULER_WALL_S` | settings | per-run wall cap |
| `NM_SCHEDULER_MISSED_GRACE_S` | 300 | late-vs-missed grace |
| `NM_SCHEDULER_CLAIM_STALE_S` | 300 | firing-claim steal age |
| `NM_SCHEDULER_MIN_INTERVAL_S` | 10 | smallest `every` interval |
| `NM_SCHEDULER_MAX_INTERVAL_S` | 0 | `set_interval` ceiling |
| `NM_SCHEDULER_MIN_TICK_S` / `MIN_WALL_S` | 5 / 10 | ctor floors |
| `NM_SCHEDULER_RETRY_DELAY_FLOOR_S` | 10 | retry delay floor |
| `NM_SCHEDULER_DETACHED_CAP` | profile (2/4/8) | concurrent detached runs; explicit 0 = unlimited |
| `NM_SCHEDULER_DUE_BATCH` | 128 (termux 32) | due rows materialized per tick/catch-up batch; all due still run, explicit 0 = one query |
| `NM_SCHEDULER_RESULT_LIMIT` | 2000 | stored result chars |
| `NM_SCHEDULER_RUN_HISTORY_LIMIT` | 200 | run rows kept per job |
| `NM_SCHEDULER_REDELIVER_S` | 120 | notification redelivery sweep |

## Registrar census (boot)

Boot (`PartnerRuntime.start`) registers ~95 jobs via `ensure_*`
registrars, each idempotent by name: snapshot prune, memory
consolidation/maintenance, daily quiz, season tick, persona,
briefing/pulses, finance alerts+digest, group digest/ritual/rhythm,
watchers, rooms, heartbeat, news/desks, explore, outcome steward,
immune/failure/calibration loops, unified-scheduler tick, shows, …
Surfaces round wired the two registrars boot never called — Gmail
triage (`gmail triage`, daily 08:00, no-op until Gmail connects) and
weekly red-team (`redteam weekly`, Sun 03:00, workstation-only) —
onto the canonical engine; their async user-scheduler registrars now
delegate to the same run-once functions. Finance alerts/digest were
already live via `finance/jobs.py` (the async twins in
`finance/alerts.py`/`digest.py` delegate to the same composition).
Party tick, economy auto-claim/nudge and channel heartbeat have no
registrar on this branch (they live on unmerged branches) — nothing
to wire here; when those merge, register them the same way.
Registrar-churn round wired the six formerly-dead `ensure_schedule`
registrars onto the canonical engine with real tick tools:
community event reminders (`__community_event_reminders_tick__`),
contracts portfolio, regulatory watch (honest no-op until a
`regulatory_fetcher` is wired in context/extras), guardrails daily
(alert-only; spend actions surface, never auto-execute without a
mandate-gated executor), price watch, saved search, plus evergreen
repost (`__evergreen_tick__`; reports due winners, posts only when
a publish_fn is wired). `install_evergreen_job` /
`install_weekly_content_job` / `install_shorts_publisher_job` and
the finance async twins delegate to the live canonical registrars
when handed the agent scheduler; afternoon/evening pulse wrappers
delegate to `morning_pulse.ensure_slot_job`. Inbox `@remind` and
CoreMind NL "remind me in N minutes" create canonical
`reminder: …` message jobs. Disable-via-config (memory cadence,
shadow parity, pulse slots, motivation, improvement tick,
cognitive loop) removes the persisted job.

## Try it

```
/schedule list
/schedule list 2 per 15 failed
/schedule health
/schedule add goodnight 22:00 message goodnight 🌙
/schedule add "my job" every 5m message hi
/schedule explain goodnight
/schedule preview goodnight 5
/schedule update goodnight retry=3 missed=skip
/schedule pause goodnight
/schedule resume goodnight
/schedule revive dead
nm schedule list all --json
nm schedule explain goodnight
```
