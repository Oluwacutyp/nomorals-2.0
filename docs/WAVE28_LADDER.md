# Wave 28 — Capability ladder: arena living world + home automation

Builder E. Base main `56aef927` (wave 27). Two new vertical
missions (17 total), benchmarked against the best existing
systems in each domain and surpassing them *together*,
end-to-end, through real product code. No real traffic,
credentials, devices, or network anywhere; simulated surfaces
are only the tenant/member/device ids, injected clocks/rng,
and — for home — the shipped `FakeHomeBackend` transport
double. Ladder files only (`nomorals/capability_ladder/`),
tests, and this doc; no arena/home product edits, no push.

## Mission 1: `arena_living_world_governance`

Benchmark class: Septorch-class arena bots — one world, one
clock, a preset cast, rotating headlines, and a tick that
advances however many times the scheduler fires.

Seeded variant (`variants.arena_living_world_variant`, held-out
= seed + `HELDOUT_OFFSET`): two tenants on different presets
(day-phase London/Lagos/New York vs night-phase Tokyo at the
same 12:00 UTC instant, January so no DST edge), seeded fund,
referendum tax rate, 8–11 living days, 6-thread duplicate
storm.

- **v1** (`v1:septorch-class-single-world-utc-clock-preset-cast`):
  the benchmark as it ships — check-in streaks, taxed work,
  club, citizen referendum enacting a tax law — but one global
  world/cast/law for every group, a single UTC clock, rotating
  preset headlines, and every duplicate firing advances the
  world and re-notifies. Not sabotage: single-group amounts
  and the passed-referendum tax are correct.
- **v2** drives the real arena, no reimplemented toy logic:
  `Arena` (`configure` admin-only, `checkin`/`work`/
  `enter_club`/`hustle`, `register_citizen`,
  `propose_referendum`/`referendum_vote`/`close_referendum`,
  `status`/`offices`/`wallet`/`clock`, `living_world`/
  `news_feed`/`tick_status`) + scheduling (`run_tick_batch`
  daily for both tenants with duplicate batch + direct
  backstop firing of the same slot each day, a concurrent
  duplicate storm on a fresh slot, `plan_tick_batch` fairness
  over a 6-tenant fleet) + command `dispatch`. The passed
  referendum (2 yes / 1 no after a changed vote; stranger vote
  and early close refused) bends the next shift's withholding
  in tenant A only; tenant B's failed referendum bends
  nothing. State lives in the mission tmp workdir.
- **Independent verifier** (`verifiers.verify_arena_living`)
  recomputes tenant-local phases from timezone + windows with
  its own zoneinfo arithmetic, check-in/work/club/hustle
  amounts and both wallet balances (dirty money included),
  referendum tax floor arithmetic, tick-ledger claim/duplicate
  counts (claimed = days + storm slot; duplicates = direct
  firings + storm losers), and living novelty (unique
  headlines *and* fingerprints, disjoint generated casts, no
  member/tenant ids as NPCs, day counter = days ticked).
  Criteria weights sum to 1: tick exactly-once 0.20, living
  NPC/news novelty 0.20, day/night economy 0.20, governance
  referendum effects 0.20, tenant isolation 0.10, duplicate
  notify/repay exactly-once 0.10.

## Mission 2: `home_automation_safety_energy`

Benchmark class: Home Assistant / Alexa / Google Home /
HomeKit hubs — discovery, scenes, routines, away control and
an energy dashboard all exist; the failure classes below are
what they ship with.

Seeded variant (`variants.home_automation_variant`): owner/
member/guest principals, seeded rooms/device names/serial,
presence grace + occupancy TTL, scene temperature, heater/
fridge/lamp wattages, peak/off-peak rates, an energy budget
seeded under the true total, shed target.

- **v1** (`v1:hub-class-last-signal-presence-authenticated-locks-fifo-away-queue`):
  last-signal presence (a Wi-Fi drop flips the house away,
  vacation override not sticky), any authenticated user or
  routine can unlock/open, all-or-nothing scene that aborts
  on first failure behind one boolean, FIFO away queue with
  no TTL/idempotency (the stale unlock fires on reconnect,
  duplicates replay), flat-rate sample-and-hold energy with
  no critical-load protection, and the same lamp via two
  ecosystems as two devices on the cloud route. Owner unlock
  works in v1 too — sovereignty is not the gap, everyone
  else is.
- **v2** drives the real home department: `HomeHub` over
  `FakeHomeBackend` (local + cloud route for the same lamp
  serial), `ControlGate` persisted in the workdir (refusal
  before transport, actuation log proves it), `DeviceRegistry`
  dedupe/local-route choice, `PresenceTracker` hysteresis
  (weak vote, silence grace, strong signals, vacation/guest
  overrides, occupancy TTL), `InterlockEngine` via hub
  control (owner immediate in away mode; guest denied with
  zero actuations; member confirm + single-use token reuse
  refused; guest egress allowed; automation garage denied
  until owner-preauthorized), `Scene` dry-run + partial
  failure (backend jam on action 1, actions 2–3 land,
  per-action report, retry completes), away `CommandQueue`
  through hub offline control (duplicate deduped, stale
  unlock expires at TTL and never fires — lock stays locked,
  fresh lamp command executes, post-completion duplicate
  deduped), and `EnergyLedger` trapezoidal peak-tariff kWh/
  cost, budget over/alert, always-on anomaly, load-shed plan
  shedding the heater while protecting the critical fridge.
- **Independent verifier** (`verifiers.verify_home_automation`)
  recomputes the presence transition sequence, interlock
  decisions with actuation counts, scene outcomes, queue
  outcomes, and exact energy arithmetic (kWh, cost, budget
  fraction) from variant wattages/hours/rates. Criteria
  weights sum to 1: presence hysteresis 0.20, safety
  interlock + owner sovereignty 0.25, scene partial failure
  0.15, away queue TTL/idempotency 0.20, energy budget/
  tariff/shed 0.15, registry/gate/local route 0.05.

## Failure learning + daily inclusion

Both missions follow the ladder contract: v1 failure
categories are recorded, the strategy change names the root
causes, and the same variant plus a fresh held-out variant
both re-prove (learning delta asserted > 0.4 in tests).
Included in the daily run by construction — `run_ladder`
(and therefore the daily tick) defaults to all `MISSIONS`,
now 17.

## Scores (local slice, simulated surfaces)

| mission | seed | v1 | v2 same variant | v2 held-out |
|---|---|---|---|---|
| arena | 17 | 0.5233 | 1.0 | 1.0 |
| arena | 4242 | 0.5233 | 1.0 | 1.0 |
| home | 17 | 0.4664 | 1.0 | 1.0 |
| home | 4242 | 0.4664 | 1.0 | 1.0 |

Full ladder at seed 17: 17/17 held-out passed, before-mean
0.3452, held-out mean 1.0, claim level `local_slice_only`.
A 40-seed sweep of both missions (each seed also runs its
held-out variant) scored v2 = 1.0 same + held-out throughout.
v1 fails every named category in both missions at both
seeds above.

## Mission-count pins updated (15 → 17, minimal)

`tests/test_wave17_capability_ladder.py`,
`tests/test_wave19_ladder.py`, `tests/test_wave20_ladder.py`,
`tests/test_wave21_ladder.py`,
`tests/test_wave23_radar_ladder.py`,
`tests/test_wave24_ladder.py` — only the lines pinning the
mission count / full-ladder totals.

## Product bug found (RESOLVED by wave-28 integrator)

`Arena.configure`'s docstring says "System owner is refused:
tenant settings belong to the group's own principals", but
`configure(..., role="owner", ...)` is **allowed** (verified
by probe at base `56aef927`): the `can()` mapping grants
`tenant.economy_admin` to the owner role. Member configure
is correctly refused (`not_admin`), which is what the
mission asserts. Resolution: tenant sovereignty is the intent, and bare
`owner` was the leak — it aliased to `group_owner`, so any
caller passing the system-owner vocabulary silently gained
tenant config. The alias is removed: `system_owner` and bare
`owner` are both refused `not_admin`; only explicit
`group_owner`/`group_admin` (the room's own principals)
configure. Docstring states the vocabulary; pinned in
`tests/test_wave28_integrator.py`.

Also observed, by design but worth knowing: a duplicate
`run_tick_batch` firing is suppressed by the deterministic
op-id receipt replay, so `tick_status.duplicates_suppressed`
does not increment for batch duplicates (it increments for
direct slot-ledger duplicates, which the mission also
fires). Exactly-once holds either way; the accounting just
splits across two mechanisms.

## Live proof still owed (never claim otherwise)

This is a local slice with simulated surfaces. Still owed:
the arena behaviour on real Telegram/WhatsApp rooms (real
scheduler firing the tick tool, real duplicate-delivery
shapes, a second tenant admin observing isolation live) and
the home behaviour on real hardware (Matter/HomeKit/Alexa/
Google commissioning, real lock/garage actuation, live
presence signals, meter ingest), plus the standing ladder
gates (live provider probe, deployment smoke on the
deployment host, daily timer firing there). Claim level
stays `local_slice_only`.
