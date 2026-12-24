# Wave 28 — HomeHub surface wiring, sun feed, energy ingest (builder C)

Closes the three "still owed" items from `docs/WAVE27_HOME.md` that
were code, not hardware: HomeHub in chat/CLI/partner surfaces, a
sun-times provider feed, and the energy ingest polling loop.

## What was wired

- **Shared command layer** `integrations/home/surface.py`
  (`HomeSurface` + `parse_tokens`): one dispatch and one text grammar
  for all three surfaces, so chat, CLI and the brain tool cannot
  drift. Command groups: `devices` (list/discover/room/type),
  `rooms` (list/devices/assign), `scenes` (list/run/plan/capture/
  add), `routines` (list/run/add/enable/disable/tick), `presence`
  (status/signal/override/motion), `energy` (summary/poll/anomalies/
  shed/start/stop/status), `safety` (status/audit/hazard plan or
  execute), `away` (status/online/offline/drain/queue), `control
  <verb> <device>`, `sun`, `hub`, `tick`.
- **Brain tool** `tools/smarthome.py`: hub actions dispatch through
  the surface; the hub is built lazily over the integration's native
  WeMo/Z-Wave backends sharing the owner's control gate, legacy
  `discover` syncs the hub registry from known devices (no second
  scan), `init_home_hub()` injects a hub for tests. Legacy actions
  and shapes unchanged.
- **Chat** `agents/partner/runtime_smarthome.py`: same groups in
  `/smarthome …`; the lane is the owner (sovereign, never
  confirm-gated), `as member|guest|tenant|automation <name> …`
  downgrades the principal (never upgrades) so household members get
  the confirm-token flow in chat text.
- **CLI** `cmdline/commands/smarthome.py`: same groups via
  `_cmd_hub`, human text + `--json`, `--as ROLE`/`--name` principal.
  `register_hub_subparsers(smarthome_sub)` is exported for the
  integrator: `cmdline/parser.py`'s smarthome builder (outside this
  lane) needs one call to it for `nm smarthome devices|rooms|…` to
  parse end-to-end. Until then the handler is proven against an
  argparse tree built with that helper (test below).

## Authorization

Owner sovereignty preserved end-to-end: the owner is never denied or
confirm-gated on any surface. Confirm tokens bite where Wave 27's
interlocks say — a member's critical action (unlock, garage open,
oven on) returns `needs_confirmation` with a single-use expiring
token and the device untouched; resending `confirm <token>` executes;
replay does not. Guests/tenants are denied critical control and all
reconfiguration (presence override, away online/offline, hazard
execution, pre-authorized routine authoring are owner-only);
refusals are named `CapabilityDenied` before any transport use.

## Sun-times provider (`integrations/home/sun.py`)

NOAA solar equations computed locally — fractional year, equation of
time, declination, hour angle at 90.833° zenith. No network, no key.
Config is owner-set (`NM_HOME_LATITUDE`, `NM_HOME_LONGITUDE`,
`NM_HOME_TZ_OFFSET_HOURS`); unconfigured is a named absence, never a
guessed location. Polar day/night is data (`polar: day|night`, no
fabricated sunrise). `HomeHub.refresh_sun_times()` feeds
`RoutineEngine.sun_times`; `HomeHub.tick()` refreshes on date change,
applies presence-silence transitions, and fires time/sun/presence
routines for the current local minute (deterministic under an
injected clock). Spot accuracy vs published times: NYC 2024-06-21
05:25/20:30 EDT, London 2024-12-21 08:04/15:53 GMT, Sydney
2024-12-21 05:41/20:05 AEDT — within a minute.

## Energy ingest (`integrations/home/energy_poll.py`)

`EnergyPoller` sweeps every registry device's best route (reads open;
gate never consulted), extracts watts from explicit keys only
(WeMo Insight `current_power_mw`, `power_w`/`watts`/…; bare `power`
is unit-ambiguous and deliberately not read), records into the Wave
27 ledger under uid + room, marks critical loads (freezer/fridge/
medical type, `critical` group/state) so shed plans protect them.
No-meter devices skip by name, read failures are named error entries,
an all-fail sweep backs the loop off exponentially (capped) and any
success resets it. `energy start|stop` runs it as a daemon thread
with interruptible sleep; `energy poll` is one sweep.

## Proof

- `tests/test_wave28_home.py` — 21 isolated tests (fake backend,
  injected clocks/sleepers, no sockets): NOAA known times + polar +
  env config, watts extraction, poll sweep/skip/error, ledger kWh +
  room aggregation + critical shed protection, loop backoff/reset,
  sunset routine firing at the sunset minute, presence-silence tick,
  surface devices/rooms/scenes/presence/energy/safety/away/sun,
  owner-immediate vs member confirm-token (incl. replay refusal),
  guest/member reconfiguration denials, tool dispatch + register
  schema, chat commands incl. member token round-trip, CLI handler +
  parser helper incl. token round-trip.
- Regression: `test_wave27_home`, `test_home_gate`,
  `test_home_smarthome_wiring` green alongside (73 tests combined
  with wave 28). `test_gapfix_wemo_c1` tool/CLI subset green except
  the pre-existing tool-count test, which fails in this sandbox for
  missing `numpy` (unrelated modules fail to register), not home.
- Ruff clean on all touched files (pre-existing findings in
  `emulators.py`/`wemo.py`/`zwave.py`/`tools/smarthome.py` import
  order left untouched).

## Still owed (never claimed)

- ~~`cmdline/parser.py` call~~ LANDED (wave-28 integrator):
  `nm smarthome <hub-group>` parses end-to-end.
- ~~Scheduler tick~~ LANDED: `integrations/home/jobs.py`
  `ensure_home_jobs` at partner boot (every 1m,
  `NM_HOME_TICK_CADENCE`, off retires) firing `__home_tick__`
  (hub tick + energy sweep; daemon `energy start` unchanged).
- Live proof unchanged from Wave 27: real Matter/HomeKit/Alexa/
  Google commissioning and radios need hardware + accounts; live
  Insight/Z-Wave meter polling needs the owner's devices on LAN.
- DST transitions for the sun provider are the owner's
  `NM_HOME_TZ_OFFSET_HOURS` to set (or per-date offset override);
  no tz database is bundled.
