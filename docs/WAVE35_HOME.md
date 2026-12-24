# Wave 35 — Home/away deeper: Matter/HA adapters, security patrol, energy arbitrage, multi-home tenants (builder D)

Waves 27–32 built the home department and deepened geofence/away,
energy optimization, health and learning. Four gaps remained against
the benchmarks (Matter multi-admin + HA, Ring/SimpliSafe/Alarmo,
Octopus Flux/Tibber + V2G, Google Home households / SmartThings
locations): bridges could *translate* but not *speak*, away mode had
no armed patrol, the battery optimizer saw one price and no wear,
and the hub had one implicit household. Fake backends only; no push
or census from this builder.

## Matter + HA bridge adapters (`integrations/home/matter_ha.py`)

Real `HomeBackend`s over strict fake transports (emulator idiom;
real Matter radio/CSA stack and a real HA instance + token are owed
live proof, never claimed). The owner per-device gate stands in
front of every command, exactly like WeMo/Z-Wave.

- `FakeMatterTransport`: nodes/endpoints/clusters/attributes,
  commissioning window + 11-digit setup-code match (wrong code,
  closed window, duplicate node all refused by name), cluster
  command validation (unknown cluster/command/missing fields),
  subscriptions, failure injection, assertion log.
- `MatterBridgeBackend`: clusters → capabilities; honest scaling
  (level 0–254 ↔ %, thermostat/temperature centidegrees, covering
  percent-100ths where 0 = open, battery 0–200 ↔ %, power mW → W,
  door-lock states incl. not-fully-locked); control invokes the
  cluster command and returns read-back state; unavailable node is
  a named `NetworkError`.
- `FakeHATransport`: HA REST shapes — `/states` entities, area +
  device registries, `call_service` with domain/service validation
  (wrong-domain targets refused) and realistic state mutation.
- `HomeAssistantBridgeBackend`: entity_id is the device id, area is
  the room, device-registry serial feeds dedupe, `unavailable` is
  data, non-device domains (sun/person/…) are skipped by name in
  discovery notes, brightness 0–255 ↔ %, binary-sensor device
  classes (door/motion/smoke…) map to contact/occupancy/alarm
  state, service call + read-back per verb.
- Same serial via Matter **and** HA merges into one registry record
  with two local routes; control uses the owner-enabled route.
- `HomeHub.attach_matter_bridge` / `attach_ha_bridge`,
  `bridge_status` (parity + multi-admin), `bridge_export`.
  Sibling fix: multi-admin share codes are now `shr_`-prefixed
  (bare `token_urlsafe` can start with `-`, the Wave 32 CLI lesson).

## Away security patrol (`integrations/home/patrol.py`)

- Armed modes `away`/`vacation`/`night`/disarmed; night arms the
  perimeter only (interior motion is the household asleep). Hazards
  (smoke/CO/leak/gas) alarm in every mode, disarmed and bypassed
  sensor included — fire does not wait for arming.
- Exit delay, entry delay with **follower zones** (interior motion
  during entry delay neither alarms nor corroborates; expiry
  undisarmed is the intrusion), disarm cancels the countdown.
- Corroboration: single interior motion = `suspicious` (snapshot +
  notify, no siren); two-zone motion with no entry event, a second
  perimeter breach, or camera person detection = confirmed
  `intrusion` (lights/snapshot/siren/notify plan). Response plans
  never unlock or open anything, whatever a step claims.
- Bypass is owner-only at the surface, per-sensor, expiring,
  reasoned. Repeated false alarms earn a noisy-sensor *suggestion*,
  never an automatic bypass.
- `patrol_sweep`: severity-ordered findings (unlocked/open entries,
  oven on while armed, unavailable/stale sensors, low batteries,
  hazard state) + coverage (entry points protected, per-room
  sensing, blind-spot rooms named). No sweep while armed past the
  interval is itself a finding (`patrol_stale` in hub tick).
- Hub: `ingest_security_event` executes confirmed plans through
  gated control only under owner opt-in (`patrol_auto_respond`) or
  explicit `execute=True`; entry-delay expiry in `tick()` likewise.
  Incidents acknowledge/resolve with audit.

## Energy arbitrage (`integrations/home/arbitrage.py`)

Exact DP over discretized SoC with two prices, where Wave 32 had one:

- Charge from solar surplus first, priced at forgone export value —
  except the share that would have been curtailed at the export
  cap, which is genuinely free (`solar_curtailed_avoided_kwh`) —
  then grid import within the import cap (baseline occupies some).
- Discharge offsets home import first (import price), exports the
  rest within the export cap (export price), and is never dumped:
  wasteful transitions are infeasible.
- Degradation priced per kWh throughput: a spread thinner than wear
  + losses returns an idle plan, `no_profitable_spread` — no cycling
  for a loss dressed as activity. Equivalent-full-cycle budget via
  penalty search, re-priced at true wear cost. Negative prices
  charge. Reserve floor + terminal SoC as Wave 32. Optional carbon
  price in the same objective.
- EV/V2G: departure slot + required SoC prunes the DP (unreachable
  is named `departure_soc_unreachable`); no actions after departure.
- `compare_strategies`: idle vs self-consumption vs full arbitrage.
- Hub `energy_arbitrage` converts tariff slots with export
  price/ratio when no market slots are supplied.

## Multi-home tenants (`integrations/home/tenants.py`)

Public-first: owners are principals of *their* home, not guests in
Stephanie's.

- Homes with per-home membership; a role exists inside one home —
  owner of A is a stranger to B (no cross-home control, visibility,
  or audit). Anyone may create a home and is sovereign in it;
  that grants nothing elsewhere. A platform operator may list homes
  but gains **no device rights** from that alone.
- Devices belong to exactly one home; assignment is that home's
  owner's act, reassignment needs both owners (no land grab),
  quotas are named refusals. Unassigned devices keep legacy
  single-home behaviour, so existing hubs are untouched; once
  assigned, `HomeHub.control` checks tenancy before interlocks/
  transport. Owner-granted membership scopes feed the interlocks
  (scoped tenant confirms critical actions; unscoped is denied).
- Invitations: expiring, single-use, `inv_`-prefixed, carrying
  role/rooms/devices/scopes and optional membership duration
  (lease/weekend); expiry is swept in hub tick and audited per
  home; owners never expire out of their own home.
- Guests/tenants see/control only allowed rooms/devices; members
  run the home but cannot reconfigure tenancy; only the home owner
  invites/revokes/assigns. Audit logs are per-home, owner/member
  eyes only.

## Chat commands (shared surface)

New actions on `surface.py` + `parse_tokens` (one grammar for
chat/CLI/brain), plus deeper ops in existing groups:

```
bridges  status|parity | export <ecosystem>
         | share <fabric> <device...> | revoke <fabric>
security status | arm [away|vacation|night] | disarm | patrol
         | event <kind> [device] | ack|resolve <incident> [false]
         | bypass <device> [minutes] | auto-respond on|off
homes    list | create <name> | invite <home> [role] | accept <code>
         | assign <device> to <home> | members|devices|audit <home>
         | revoke <home> <person>
energy   arbitrage <capacity-kwh> <soc-kwh> [reserve] [export-price]
away     patrol
```

Authorization: share/revoke, bypass and auto-respond are owner-only;
arm/disarm/ack are member+ (guests/tenants cannot disarm the house
they are visiting); security events are member/automation; tenancy
ops are enforced by home ownership, not surface role — a guest who
created a home is its owner there and nobody elsewhere. Refusals are
named `CapabilityDenied` before transport; the home owner is never
denied or confirm-gated in their own home.

**Integrator wiring owed (outside home ownership):** add
`"bridges", "security", "homes"` to `HUB_ACTIONS` in
`nomorals/tools/smarthome.py` (chat + CLI + brain all route through
it) and help text in `runtime_smarthome.py` / CLI renderer. Until
then `energy arbitrage` and `away patrol` already flow through the
existing groups; the three new groups work at the surface layer
(proven in tests) but are not yet reachable from chat.

## Proof

- `tests/test_wave35_home.py` — 37 isolated tests (fake transports,
  injected clocks, no sockets): commissioning window/code/duplicate,
  Matter scaling + gated control + lock/thermostat/unavailable,
  cluster validation; HA discovery/areas/serial/skip-domains,
  service control + read-back, unavailable/wrong-domain, Matter+HA
  serial merge with enabled-route choice, bridges surface
  authorization; patrol disarmed/hazard, exit/entry delay +
  follower + expiry, suspicious vs corroborated intrusion, night
  perimeter, bypass expiry, sweep findings/coverage/blind spots,
  stale patrol, noisy-sensor suggestion, auto-respond execution
  (never unlocks), surface authorization; arbitrage spread profit,
  degradation no-trade, reserve/export caps, solar opportunity cost
  vs curtailed-free, negative prices, cycle budget, V2G departure
  (reachable + unreachable), strategy comparison, hub/surface
  arbitrage; tenancy cross-home denial, tenant room/scope/confirm
  flow, visibility isolation, invite lifecycle + expiry, quotas/
  land-grab/audit isolation, platform-operator no-rights, surface
  onboarding; chat grammar round-trips, status/tick composition.
- Regression green alongside: wave 27 + 28 + 32 home, home gate,
  smarthome wiring, WeMo, Z-Wave, smarthome failures, home defaults
  (200 tests total in the combined run).
- `py_compile` clean, line-length clean on touched files (ruff is
  not installed in the sandbox venv; not claimed).

## Still owed (never claimed)

- Live proof: real Matter commissioning (Thread/Wi-Fi radio, CSA
  stack, multi-admin fabrics), real HA instance (REST/websocket,
  long-lived token, area/device registries), real alarm sensors/
  sirens/cameras feeding patrol events, real tariff/export/solar
  feeds and inverter/EV control executing arbitrage plans.
- Persistence of patrol state, tenancy, invites and arbitrage plans
  across restarts (registry/gate persist; these departments are
  in-memory like presence/energy today) — a storage wave.
- Chat/CLI/brain reachability of the three new groups (the
  `HUB_ACTIONS` integrator line above), and human-text renderers
  for the new results.
