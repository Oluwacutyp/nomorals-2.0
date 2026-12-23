# Wave 27 — Home automation audit & gaps (builder D)

## What existed

- `nomorals/integrations/smarthome_integration.py` — Home Assistant
  REST/WebSocket client: device list, light/thermostat/lock control,
  HA scenes + automation creation, areas, camera snapshot, templates,
  proactive alerts.
- `nomorals/integrations/home/` — native WeMo (UPnP/SOAP) and Z-Wave
  (RaZberry) backends under one `HomeBackend` contract, per-device
  owner control gate (default off), WeMo subscriptions, protocol
  emulators as test oracles.
- Chat/CLI surfaces (`tools/smarthome.py`, `cmdline/commands/smarthome.py`,
  `agents/partner/runtime_smarthome.py`).

## Audit vs Matter / HomeKit / Alexa / Google Home / Home Assistant

| Capability | Benchmark | Before | Wave 27 |
|---|---|---|---|
| Unified device registry | HA device/entity registry, Matter fabrics, HomeKit rooms | per-backend dicts; same device via 2 routes = 2 devices | `registry.py`: serial/name dedupe, multi-route records, rooms/floors/groups/aliases, identity (manufacturer/model/serial/firmware), staleness, atomic persistence, ambiguity as named error |
| Route choice | Matter multi-admin, local-first | whichever backend was asked | best route = owner-enabled → local → priority; cloud never silently preferred |
| Scenes | HomeKit scenes, HA `scene.create` | HA entities only | `scenes.py`: local scenes, capture-from-live-state, dry-run plan, per-action partial-failure report |
| Routines/automations | Alexa/Google routines, HA automations | HA payloads only | triggers (manual/time/sun±offset/presence/state), conditions (mode/time-window/device-state), run modes, cooldown, skip reasons reported |
| Presence | HA person/zones, Nest Home/Away, HomeKit people | none | `presence.py`: fused signals with hysteresis (weak Wi-Fi vote ≠ away), silence-based away, vacation/guest owner overrides, room occupancy TTL, transition events |
| Energy | HA Energy, Sense/Emporia, Alexa Energy | raw meter state only | `energy.py`: trapezoidal kWh, peak/off-peak tariffs (midnight wrap), per-device/room/home cost, budget alerts, always-on/spike anomalies, critical-load-protected shed plan |
| Safety interlocks | HomeKit lock/garage confirmation, HA alarm, Alexa guard | binary per-device gate only; lock = lamp | `safety.py`: risk tiers, principals (owner/member/guest/tenant/automation), single-use expiring confirm tokens, scoped guests, owner-preauthorized routines, hazard plans (smoke/CO/leak/intrusion, egress-first), watchdogs (garage-open, oven-unattended, unlocked-away, freezer-warm), full audit log |
| Owner sovereignty | — (Devon rule) | gate default-off | owner **always** allowed immediately (logged, never denied/delayed); emergency egress from inside always allowed for anyone; guards stop hijack/accidents, never cage the owner |
| Ecosystem bridges | Matter clusters, HomeKit services, Alexa/Google traits | none | `bridges.py`: export/import translation for matter/homekit/alexa/google/homeassistant with explicit lost-capability + unsupported reports, per-ecosystem parity report, Matter-style multi-admin share codes (expiring, single-use, revocable, uid-scoped), fake ecosystem transport |
| Away parity | HA remote, HomeKit hub, Alexa/Google cloud | live local path assumed | `away.py`: identical local/remote control API, offline command queue (idempotency keys, TTL — a stale unlock never fires late, priority, retry/dead-letter, drops reported), versioned state sync with conflict reporting |
| Composition | — | surfaces called backends directly | `hub.py` `HomeHub`: discover-all (partial failure degrades named, all-fail raises), resolve → interlock → gate → best route, scenes/routines/hazards through the same gated path, status-as-data incl. parity + watchdogs |
| Test doubles | emulator-as-oracle | wire emulators | `fakes.py` `FakeHomeBackend`: strict in-memory backend, actuation log proves refused control never reaches a device |

## Proof

- `tests/test_wave27_home.py` — 29 isolated tests (fake backends/
  transports, injected clocks, no sockets): dedupe/route choice,
  presence hysteresis, kWh/tariff math, confirm-token lifecycle,
  guest/automation denial + egress + owner sovereignty, scene
  partial failure, sun/presence/state triggers + cooldown, bridge
  parity/losses, multi-admin lifecycle, queue idempotency/TTL/
  priority/dead-letter, state-sync conflicts, hub end-to-end
  (gate refusal before transport, offline queue → drain, hazard
  execution, partial discovery failure).
- Existing home suites still green alongside: `test_home_gate`,
  `test_home_wemo`, `test_home_zwave`, `test_home_smarthome_wiring`
  (84 tests total in the combined isolated run).
- Ruff clean on the home package + new tests.

## Still owed (never claimed)

- Live proof: real Matter commissioning/multi-admin, HomeKit pairing,
  Alexa skill / Google Home action hosting, Zigbee/Thread radios —
  these need hardware + cloud accounts; the translation, sharing and
  parity layers are code-complete against fake transports.
- Wiring `HomeHub` into chat/CLI/partner surfaces (command surface is
  another builder's lane this wave) and a sun-times provider feed
  (engine consumes `sun_times`; provider not yet attached).
- Energy ingest from live Insight/Z-Wave meter reads into the ledger
  (ledger + math proven; live polling loop not attached).
