# Wave 27 — Arena: tick scheduling, 43-command dispatch, living people (builder A)

Base: main `cbb6ab22` (wave 26). Arena package only + tests +
this doc; no shared registry files edited, no push. Fake
scheduler/transport only in tests.

Wave 26 left three declared-but-unwired gaps: tick scheduling
was "integrator's", the 43 `COMMAND_INTENTS` were data nobody
dispatched, and the living world generated events but had no
people in it. Wave 27 closes all three arena-side and reduces
the integrator's remaining work to two bindings (below).

## 1. Tick scheduling (`nomorals/arena/scheduling.py`)

Canonical `schedule_jobs` seam, house registrar pattern
(`news_jobs.py` / `economy_jobs.py`):

- `ensure_arena_tick_jobs(scheduler)` registers via
  `nomorals.scheduler.ensure.ensure_job` (the canonical
  idempotent upsert: in-place reconcile, owner disable/routine/
  overlap edits and run history survive boot re-registration):
  - `arena living-world tick` — `every 15m` heartbeat,
    routine, `overlap_policy=skip`,
    `missed_fire_policy=fire_now`, tool payload
    `{"tool": "__arena_tick__", "args": {"action": "tick"}}`;
  - `arena living-world daily backstop` — `cron 7 0 * * *`,
    same payload with `action=backstop`, so a disabled/edited
    heartbeat still guarantees one firing per UTC day;
  - optional per-tenant `arena tick <tenant>` —
    `daily 00:07 <tenant-tz>` (unknown zone falls back to UTC
    *in the spec*, never silently). The heartbeat alone is
    sufficient: every tenant's local day rolls inside some
    heartbeat and the tick itself is tenant-local.
- **Dry-run**: `ensure_arena_tick_jobs(None, dry_run=True)` /
  `dry_run_plan()` validates every spec against the canonical
  grammar (canonical-spec parse + cron parser) and returns the
  exact registration plan without touching a scheduler.
  Garbage specs and bad cron raise before anything is written.
- **Exactly-once tick ledger**: `Arena.tick(..., slot=...)`
  claims the slot (`floor(now/interval)`) in the tenant's own
  state before advancing. Heartbeat + backstop + restart
  catch-up + second surface firing the same slot advance the
  world once; duplicates return `duplicate_tick=True`, no
  events, no notifications. The ledger prunes by age (30d,
  bounded) and outlives the bounded op-receipt table.
  `Arena.tick_status(tenant)` exposes claimed / duplicates
  suppressed / coalesced accounting. Manual ticks without a
  slot behave exactly as wave 26.
- **Catch-up**: `catch_up_plan` — small gaps (≤8 slots) replay,
  large gaps coalesce into one tick recording the covered range
  (a late firing for a covered slot is suppressed). The living
  world simulates missed days bounded at 14 and publishes ONE
  "while you were away" digest; beyond that, time compresses
  with scaled drift and the digest says how many days were
  compressed. Missed work is accounted, never dropped, never
  replayed unboundedly (no 500 hourly raids after a holiday).
- **Per-tenant fairness**: `plan_tick_batch` serves at most
  `budget` tenants per pass, least-recently-served first with a
  deterministic tenant-hash tiebreak; every tenant is served
  within `ceil(N/budget)` passes (arithmetic starvation bound).
  `tenant_jitter_s` spreads tenants deterministically across
  the interval. `run_tick_batch(arena, tenants, ...)` is the
  firing body: deterministic op_id per (tenant, slot) + slot
  ledger (duplicate firings re-emit nothing), one tenant's
  failure is reported in `errors` and never blocks the rest,
  fairness state returned for persistence. Background-only:
  owner-interactive work never queues behind it.

## 2. Command catalog surface (`nomorals/arena/commands.py`)

All 43 `COMMAND_INTENTS` wired arena-side; shared registries
(control catalog / WA routes / parity) untouched.

- `catalog_entries()` — 43 entries as catalog data: name, verb,
  aliases, args, arity, phase, menu, blurb, `/arena_<verb>` and
  `/arena <verb>` usage, example, handler, scope, admin/mutating
  flags. Drops into catalog/help/parity tables untranslated.
- `resolve_command` / `parse_command_text` — `/arena_checkin`,
  `/arena checkin`, bare verb, alias, `/cmd@botname`.
- `dispatch(arena, tenant, member, command, args, role=...,
  op_id=<platform message id>)` — executes any of the 43 with
  real parsing: amounts (`1.5k`, `2m`, `all` = clean/bank/dirty
  as appropriate), fuzzy bottle/asset/property/job/target,
  **implicit ids** (open heist lobby, live party, member's
  monopoly game, latest referendum via `Arena.open_lobbies` —
  members are never asked for an id they were not shown),
  referendum law parsing (`propose tax_rate 5`,
  `propose club_hours 21:00-04:00`, `vote yes`), config patch
  parsing (`preset=london`, `day_window 09:00-17:00`,
  `theme.world_name=...`, admin-only enforced by the engine).
  Returns `{ok, command, result, reply, notify}` — `reply` is
  ready-to-send text, `notify` the exactly-once intents.
  Redelivered message id replays the receipt, pays nothing
  twice. Unknown/usage errors carry usage text.
- `dispatch_menu_reply` — button payload / bare number / label
  through the live menu session, then leaf actions actually
  dispatch (wave 26 returned an intent nobody ran); menu-to-menu
  returns the next render. Import-time assert: handlers cover
  `COMMAND_INTENTS` exactly (43/43 both ways) and every menu
  action dispatches.
- `help_text()` — grouped help for all 43.

**Collision audit (against `social/chat/control.py` command
dict, 805 names):** primary `arena_*` names collide with
**nothing**. Bare verbs/aliases collide for 15 intents
(`arena_home`: home/arena/menu; deposit, withdraw, work, jobs,
rent, party, heist, rob, markets, property, season, vote, tax,
passport) — so register primaries and/or the `/arena <verb>`
namespace, never bare verbs. Note `/arena` already exists as
the content/PvP arena (`challenge|raid|accept|status|run|...`)
and wave 26 declared `/arena [checkin|wallet|status|clock|menu]`
in one catalog section: the integrator merges verb routing
inside that handler, preserving existing verbs.

## 3. Living world deeper (`nomorals/arena/living.py`)

NPCs, factions, news, social dynamics — generative, real
random daily/seasonal happenings, not presets:

- **NPCs**: generated citizenry per tenant (population scales
  with real member count, 12–40). Names composed from phoneme
  banks by locale (never a preset cast), roles from the
  tenant's own institutions (club promoter, enforcement
  officer, trader, journalist, elder, fixer...), traits
  (ambition/loyalty/greed/charisma/temper/kindness), goals,
  mood, wealth/influence walks, arrivals, retirements.
- **Factions**: 3–5 generated houses/circles/unions per region
  with ideology axes, emblems, leaders (leadership changes
  hands when a challenger's influence passes the leader),
  power from members, pairwise tension matrix that escalates
  and cools from actual interactions.
- **Social dynamics**: each tenant-local day, 2–5 weighted
  interactions (alliance, feud, mentorship, rivalry, bond,
  betrayal, venture, public argument, rescue, collaboration,
  challenge, reconciliation) chosen by region/faction/traits/
  tension; relations persist and shape future pairings.
- **News**: headlines composed from the day's real state
  changes, novelty-checked (fingerprint + token similarity)
  against headline history — 20 consecutive days, zero repeats
  in tests. Injectable `living_generator(context)` may write
  the lead story; validated, novelty-gated, seeded fallback.
- **Seasonal arcs**: each season generates an arc (kind,
  protagonist faction, stakes) with phases
  emergence→escalation→climax→resolution by season progress,
  beats daily, resolves with the season into arc history +
  news. Daily happenings and arcs are generated per tenant —
  different tenant/culture/day, different world.
- **Seeded reproducibility**: a day is a pure function of
  (tenant, local date, culture, prior state); replaying the
  same days from the same state reproduces identical NPCs,
  headlines and mood (tested across two isolated arenas).
- **Exactly-once per local day**: hourly ticks never re-run a
  day; gaps simulate bounded days + one digest (see §1).
- **Tenant isolation**: all state per-tenant, seeds include the
  tenant, NPCs are generated people (never member ids), and no
  money moves here — influence is not sparks; the group-economy
  ledger stays the only money supply.
- **Feedback**: world mood gently bends the culture weights the
  wave-26 event generator reads (bounded ±0.02/day), so a tense
  week makes crackdowns likelier, a joyful one festivals.
  `Arena.living_world(tenant)` / `Arena.news_feed(tenant)`
  expose snapshot + feed; tick returns `living_advance` events
  and `arena:news:<id>` notify intents (exactly-once keys).

## Integrator needs (the only shared-file work left)

1. **Bind the tick tool**: register `__arena_tick__` in the
   scheduler tool dispatch to
   `run_tick_batch(arena, <known arena tenants>, budget=...,
   fairness=<persisted>, generator=<brain hook>,
   living_generator=<brain hook>)`, deliver returned `notify`
   via the notification ledger, persist returned `fairness`.
   Call `ensure_arena_tick_jobs(scheduler)` at boot (dry-run
   first if desired). Tenant enumeration + fairness persistence
   live integrator-side (arena state is per-tenant by design).
2. **Route commands**: add the 43 `catalog_entries()` primaries
   (or `/arena <verb>` verbs merged into the existing `/arena`
   handler, preserving content/PvP verbs) to control/WA/parity,
   dispatching to `commands.dispatch` with tenant/member/role/
   message-id; route button/bare-number replies to
   `dispatch_menu_reply`; render `reply` + menu renders per
   platform; deliver `notify` exactly-once.
3. Optional: surface `living_world`/`news_feed` as
   `/arena world` / `/arena news` verbs (not in the 43; adding
   intents is a menus.py change for a later wave), and pass the
   LLM/anticipation generators into tick.

## Honest gaps

- The two bindings above are not done here (shared files,
  other builders active); everything they call is built and
  tested arena-side with fakes.
- NPC/faction influence does not move sparks or votes directly
  (deliberate: one money supply, citizens decide elections);
  coupling is mood→event-culture weights + news.
- News composition is seeded grammar + optional generator hook;
  production brain wiring is the integrator's, as wave 26.

## Tests

`tests/test_wave27_arena.py` — 28 tests (scheduling seam +
dry-run + idempotent registration on a fake duck-typed
scheduler, exactly-once ledger, catch-up/coalesce, fairness
starvation bound, batch duplicate suppression; catalog 43/43,
resolve/parse, dispatch day/night/markets/heist/governance/
monopoly/config/menu-leaf; living genesis, once-per-day,
reproducibility + isolation, 20-day headline novelty, digest +
compression, generator hook, seasonal arc, preset culture):

```
env -i HOME=/tmp PATH=$PATH ~/workspace/nomorals-sandbox/venv/bin/python \
  -m pytest tests/test_wave27_arena.py tests/test_wave26_arena.py -q
# 59 passed
```
