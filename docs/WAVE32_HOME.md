# Wave 32 — Home/away deeper: geofence, energy optimization, device health, routine learning (builder D)

Waves 27–28 built the home department (registry, scenes/routines,
presence assertions, energy ledger, safety, bridges, away queue) and
wired it into chat/CLI/brain. Wave 32 deepens the four places that
were still shallow against HA zones/person + energy, Nest Home/Away,
Alexa Hunches/Guard, Google Home suggestions, SmartThings/Hue device
health, and tariff/battery optimizers (Octopus/Tibber class). Fake
backends only; no push from this builder.

## Geofence presence + away mode (`integrations/home/geofence.py`)

- `GeofenceEngine`: circle/polygon zones, enter/exit **hysteresis**
  (exit radius = enter + margin), **dwell** before a transition
  confirms (driving past ≠ arriving), accuracy-circle straddle =
  `uncertain` (recorded, never acted on), stale/future fixes rejected
  by name, teleport/spoof-speed fixes **held** until a following fix
  confirms the jump, outer **approach ring** emitting `approaching`
  with distance + closing-rate ETA. Status never exposes raw
  coordinates (zone state + rounded distance only).
- `HomeHub.ingest_location`: confirmed home enter/exit feeds Wave 27
  presence as a strong `geofence` signal and fires presence routines.
  `auto_away` is owner opt-in: last-person departure then arms the
  away plan. Approaching prepares, it **never unlocks**.
- `AwayPlanner.away_plan`: ordered plan as data — hazards (oven) off
  first, energy setback (lights/switches off, thermostat setback),
  secure last (locks/garage); already-desired skipped by name,
  critical loads (freezer/fridge/medical/network/alarm/camera,
  `critical` group) protected by name, unfixable items (unavailable
  lock, garage with no close verb) land on a severity checklist.
  `apply_away_plan` executes through the gated control path and
  **verifies post-state per step**; partial failure is reported, not
  hidden. `return_plan`: comfort + arrival lighting, unlock flagged
  `requires_owner` unless the owner confirmed — a phone's geofence
  claim is not the owner at the door. Owner sovereignty unchanged.
- Vacation simulated presence: deterministic seeded evening light
  schedule (2–4 lights, room-spread), reviewable before it runs.

## Energy optimization (`integrations/home/energy_opt.py`)

Pure functions over price slots (tariff-built or feed-supplied, with
solar surplus + carbon + baseline per slot); solar-covered share is
free in the effective price. Infeasibility is named
(`window_too_short` / `peak_cap` / `no_contiguous_window`).

- `schedule_load`: cheapest contiguous window (washer) or cheapest
  slots (interruptible EV), peak-cap aware, cost/kWh/carbon +
  savings vs earliest. `schedule_many`: priority order, capacity and
  solar reserved as loads land, unscheduled named.
- `battery_plan`: exact DP over discretized SoC — charge cheap /
  discharge dear, efficiency losses, reserve floor never crossed,
  terminal SoC ≥ starting SoC (no borrowing tomorrow to fake a
  saving; flat tariff ⇒ no cycling).
- `demand_response`: shed by comfort-cost-per-watt (owner-set), not
  biggest-first; critical protected; restore staggered in reverse
  order so rebound doesn't recreate the peak. Hub version builds
  from live metered loads + registry criticality.
- `hourly_profile`/`forecast`: median watts by local hour from ledger
  samples, labelled with basis/sample counts. Away-setback estimator.

## Device health (`integrations/home/health.py`)

- `DeviceHealthMonitor`: telemetry observations (battery, RSSI/LQI,
  availability, errors, firmware) fused with registry records into a
  0–100 score with **named deductions**, grade and status. No data =
  `unknown`, never `healthy`. Signals: unavailable, staleness
  grades, battery low/critical, weak signal/link, **flapping**
  (availability flips in a window), error rate, firmware outdated
  (only against an owner/feed-supplied latest — never guessed),
  cloud-only route, single-route no-failover.
- Battery prediction: least-squares drain rate → days-to-critical
  with sample count; one reading predicts nothing. Repeated identical
  telemetry (status/tick polling) is deduplicated so it cannot
  flatten the slope.
- `fleet`: counts, mean score, worst five, and a prioritized
  maintenance list (replace battery / update firmware / inspect).
  Hub control success/failure feeds observations automatically;
  `tick()` reports health counts + maintenance.

## Routine learning (`integrations/home/learning.py`)

Alexa-Hunches class, suggestion-only:

- Learns **only from manual** owner/member actions — automation
  actions are refused, so Devon cannot learn its own output.
  Hub control feeds the learner automatically.
- Time patterns: distinct-day support (same-evening repeats are one
  day, not a habit), weekday/weekend split, circular time clustering
  (23:55 ≈ 00:05), confidence = coverage × consistency × recency,
  every suggestion carries evidence (days, time, spread).
- Sequence patterns: B follows A within minutes on ≥3 days, with
  P(B|A) confidence.
- **Drift**: chronologically separated clusters are one habit that
  moved — merged, recent time suggested, shift reported; overlapping
  morning+evening habits stay separate.
- Feedback: rejection suppresses until support grows by 3 days;
  accepting installs into the routine engine **disabled by default**
  (enabling is owner-only on the surface) and **never
  pre-authorized** — a learned habit is not owner consent for
  critical actions.

## Parity

No new top-level actions: the same groups deepen, so chat
(`/smarthome …`), CLI (`nm smarthome …`) and the brain tool share
every op through `surface.py` + `parse_tokens`, with human-text
renderers updated in chat and CLI:

```
devices health [device]
presence zone <name> <lat> <lon> [radius] [home]
presence location <person> <lat> <lon> [accuracy] | zones | where <person>
away plan|arm [vacation] | return [dark] | simulate [seed] | auto on|off
energy optimize <name> <watts> <minutes> [deadline-hours]
energy battery <capacity-kwh> <soc-kwh> [reserve] | demand <watts> | forecast
routines learn | accept|reject <suggestion-id> [enabled]
```

Authorization: zone config, away arm/auto, and enabling a learned
routine are owner-only; location reporting is member/automation
(guests cannot spoof presence); health/plan/learn reads are open like
other reads. Refusals are named `CapabilityDenied` before transport;
the owner is never denied or confirm-gated.

Sibling fix found while regressing: confirm tokens could start with
`-` (`token_urlsafe`), which the CLI grammar parsed as a flag —
intermittent wave-28 CLI failure. Tokens are now `cfm_`-prefixed at
the source (`safety.py`), with a regression test.

## Proof

- `tests/test_wave32_home.py` — 43 isolated tests (fake backend,
  injected clocks, no sockets): haversine/polygon, dwell, accuracy
  uncertainty, exit hysteresis, stale/future/teleport handling,
  approach ETA, coordinate non-leakage; away plan order/protection/
  checklist, return-unlock owner rule, seeded simulated presence;
  contiguous/interruptible scheduling, named infeasibility, solar
  discount, capacity reservation, battery DP reserve/terminal/no-
  fake-saving, comfort-ordered demand response + staggered restore,
  tariff slots + forecast; health deductions/unknown/battery
  forecast/flapping/fleet maintenance; learning habit/sequence/
  automation-exclusion/rejection-regrowth/install-disabled/drift;
  hub geofence→presence→auto-away arm + verify, approaching-never-
  unlocks, learner feeding rules, status/tick composition; surface
  grammar + authorization + tool/chat/CLI parity on the same ops.
- Regression green alongside: wave 27 + wave 28 home, home gate,
  smarthome wiring, WeMo, Z-Wave, home defaults (158 tests total in
  the combined run).
- Ruff clean on all touched files; remaining findings are
  pre-existing in untouched `emulators.py`/`wemo.py`/`zwave.py` and
  `tools/smarthome.py` import order (noted since wave 28).

## Still owed (never claimed)

- Live proof: real phone background geofencing (iOS/Android location
  permissions, push), real tariff/carbon/solar forecast feeds, real
  battery/inverter control, live device battery/RSSI telemetry from
  Matter/Zigbee/Z-Wave radios — the engines consume those shapes and
  are proven against fakes; the feeds need hardware/accounts.
- Persistence of zones/learned feedback/health history across
  restarts (registry persists; these departments are in-memory like
  presence/energy today) — a storage wave, not silently assumed.
- Executing optimizer schedules automatically (plans are data;
  turning a schedule into timed control is owner policy to enable,
  same posture as away `auto`).
