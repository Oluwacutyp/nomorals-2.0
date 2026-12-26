# Transit realtime alerts / vehicles / trip updates (route_place_chem successor)

This document describes the realtime actions added to the
existing `route_place_chem` tool (the atlas-lab department from
PR #74, extended by the transit/isochrone successor PR #92). No
new tool is registered: the registry census is unchanged (1188
tools, declared needs-brain split unchanged, graph declared
counts unchanged), because the capability unit is the same organ
gaining actions, not a new organ. The action count goes
21 -> 24. The graph declaration for `route_place_chem` gains
truthful outputs (`geo.transit_alert`, `geo.transit_vehicle`,
`geo.transit_trip_update`) and every new action is declared
`NET_OUT` in `action_capabilities`; `status`/`sources` remain
local reads.

## Why this shape: there is no alerts endpoint

The obvious design — a `GET /alerts` rung — does not exist on
the keyless Transitous/MOTIS instance. Live-probed 2026-12-26:

- `GET https://api.transitous.org/api/v1/alerts` — 404.
- `GET https://api.transitous.org/api/v1/map/alerts` — 404.
- `GET https://api.transitous.org/gtfsrt` (and `/api/v1/gtfsrt`,
  `/api/gtfsrt`) — 404; the GTFS-RT re-export is not exposed.
- `GET /api/v1/map/routes` — 404.

MOTIS instead folds GTFS-RT / SIRI realtime feeds (delays,
cancellations, track changes, service alerts) into its routing
responses. Service alerts ride embedded on places and legs:

- In `GET /api/v6/stoptimes`, alerts appear on each departure
  entry's `place.alerts`. Amsterdam Centraal
  (`de-DELFI_000008400058`) carried 89 alert attachments across
  25 scanned departures; Paris Gare du Nord carried 38. The
  top-level `place` of the response carried none, and the
  departure entries themselves carried none — the attachment
  point is the per-entry place.
- In `GET /api/v6/plan`, alerts appear on legs and on places.
  A Paris Gare du Nord -> Chatelet plan carried an RER B leg
  alert (`cause: TECHNICAL_PROBLEM`, `effect: REDUCED_SERVICE`,
  header "RER B: Interruption Antony <> Le Guichet et
  perturbations", impact 2026-12-25 to 2026-12-28, i.e. active
  at probe time) and an Amsterdam Centraal -> Amsterdam Zuid
  plan carried 78 place alert attachments, mostly future
  construction windows in 2027. Budapest carried 21.
- `GET /api/v6/map/stops` carries no alerts at all: 175 stops
  around Amsterdam Centraal, 0 with an `alerts` field. An area
  scan therefore cannot read alerts off the stop map; it must
  scan departures at sampled stops.
- Berlin, Munich, Hamburg, Vienna, Zurich, Cologne, Frankfurt,
  Warsaw, and Prague plans at probe time carried zero alerts.
  That is a statement about those feeds at that hour, never
  proof those networks had no disruptions.

API versioning, also live-probed: `/api/v1` plan/stoptimes/
geocode/map-stops/map-trips answer; `/api/v2` and `/api/v3`
stoptimes 404; `/api/v4`, `/api/v5`, and `/api/v6` plan and
stoptimes answer; `/api/v6/geocode` 404s (geocode stays v1).
The alert-bearing surfaces used here are v6 stoptimes and v6
trip; map/trips and geocode stay on v1, matching the existing
transit actions.

## Alert shape as observed

Across 229 distinct probed alert attachments (Amsterdam, Paris,
Budapest; plan legs/places and stoptimes places):

- Fields: `cause`, `effect`, `headerText`, `descriptionText`,
  `impactPeriod`, `communicationPeriod` always present in the
  sample; `causeDetail` in about 40%, `effectDetail` in about
  12%, `url` in about 9%, `code` never observed,
  `severityLevel` never observed (229/229 absent).
- Causes observed: `CONSTRUCTION`, `UNKNOWN_CAUSE`,
  `MAINTENANCE`, `TECHNICAL_PROBLEM`.
- Effects observed: `UNKNOWN_EFFECT`, `REDUCED_SERVICE`,
  `OTHER_EFFECT`, `NO_SERVICE`, `MODIFIED_SERVICE`.
- Periods are lists of `{start, end}` ISO8601 UTC ranges and
  can be long: one Paris alert carried 7 nightly impact
  windows; Amsterdam construction alerts run months ahead.
  Future alerts are normal feed content, so "alerts found" and
  "alerts active now" are different numbers and both are
  reported.
- `descriptionText` arrives as HTML with entities
  (`<p>Trafic interrompu &#233;...</p>`, `<br>`, `<strong>`).
  The organ strips tags, unescapes entities, collapses
  whitespace, and caps text at 1000 chars with a
  `*_truncated_named` flag — feed HTML is never passed through
  raw to a caller that might render it.

## Actions

### `transit_alerts`

Scopes, exactly one of:

- Stop scope: `stop_id`, or `query`/`text` geocoded with stop
  preference (same resolution as `transit_departures`). One v6
  stoptimes scan of up to 25 departures from `depart_at`
  (default now, timezone-carrying ISO8601 as elsewhere).
- Area scope: `latitude`/`longitude` plus `radius_m`
  (50..5000, refused named outside). Stops in radius are found
  via the existing map/stops rung, then the nearest 5 stops
  (cap named in the response) are each scanned with 10
  departures. `stops_within_radius_named`,
  `stops_sampled_named`, and a `sampling_gap_note` make the
  sampling explicit; per-stop rung failures are collected in
  `failed_stops_named` and only fail the action if every
  sampled stop failed.

Optional filters: `route_name` (exact, case-insensitive, matched
against affected routes; filtered count named) and `modes`
(closed transit-mode vocabulary, refused named outside it).
`limit` caps returned alerts (1..25, refused named, never
clamped); `alerts_found_named` and `truncated_named` carry the
pre-cap truth.

Each alert row carries:

- `code` (usually null; feeds in the probe never sent one),
- `cause` / `effect` normalised against the closed GTFS-RT
  vocabularies below; an out-of-vocabulary feed value becomes
  `UNKNOWN_CAUSE`/`UNKNOWN_EFFECT` with the raw value preserved
  in `cause_raw_named`/`effect_raw_named`, never dropped and
  never passed through as if it were vocabulary,
- `cause_detail` / `effect_detail` as sent,
- `severity_level` (`UNKNOWN_SEVERITY|INFO|WARNING|SEVERE`)
  or null with `severity_absent_named: true` — absent severity
  is never defaulted to `INFO`, because 229/229 probed alerts
  omitted it and inventing a level would be fabrication,
- `header_text` / `description_text`, cleaned as above, with
  truncation flags,
- `url` only if http(s); anything else is dropped with
  `url_dropped_named: true`,
- `impact_periods` / `communication_periods`, capped at 10
  ranges each with truncation flags,
- `active_at_depart_at`: true/false computed against impact
  periods at `depart_at`, or null with
  `active_unknown_named: true` when no impact period exists —
  unknown is a named state, not a guess,
- `affected_routes` / `affected_modes` (and `affected_stops`
  in area scope), collected from the departures the alert was
  attached to, each capped at 10,
- `attachments_named`: how many scanned departures carried
  this exact alert before deduplication (dedupe key: code,
  header, description, impact periods),
- `provenance` on every row.

Response-level honesty fields: `active_named`,
`inactive_or_future_named`, `active_unknown_named`,
`route_filtered_named`, `mode_filtered_named`,
`empty_named`, and a `coverage_note` stating that no alerts
found is not proof no alerts exist — feeds without realtime
alerts, alerts on unscanned departures, and alerts outside the
scan window are all invisible to this composition. Results are
sorted active first, then unknown, then inactive/future, each
by earliest impact start.

Alongside alerts, stop scope returns
`disruption_summary_derived` (area scope:
`disruption_summaries_derived` per sampled stop):
departures scanned, cancelled count, delayed-by-300s-or-more
count, realtime vs scheduled-only counts. This is derived from
the same scan and is labelled derived in the payload;
cancellations and delays are not service alerts and are never
merged into the alert list. A stop can honestly have zero
alerts and three cancellations, and the response says both.

### `transit_vehicles`

`GET /api/v1/map/trips` over a bounding box derived from
`latitude`/`longitude` + `radius_m` (50..3000, refused named
outside), window `depart_at` .. `depart_at + minutes`
(1..30, refused named outside; default 15), fixed `zoom=15`
(the rung requires a zoom parameter; live probe showed zoom
12..18 returning identical segment sets for the same box, so
zoom is a required-but-inert parameter here and is not exposed
as a caller knob). Sizing, live-probed over a ~2km Berlin box:
60 segments / 192KB at 5 minutes, 133 / 271KB at 15, 290 /
447KB at 30; a ~9km box at 30 minutes returned 1011 segments /
1.56MB, over the organ's 1MB rung cap — hence the radius and
window caps, which refuse named instead of letting the fetch
cap fail opaquely.

Rows are trip segments: mode, route short names and trip ids
(capped at 5, truncation named), from/to place rows, departure
and arrival with scheduled counterparts and computed
`departure_delay_s`/`arrival_delay_s`, `real_time`, segment
distance, and `polyline_omitted_named` (the encoded polyline is
deliberately not carried; it is bulk geometry, and omitting it
silently would hide a choice). Segments whose both endpoints
fall outside the radius are filtered and counted in
`outside_radius_filtered_named`; mode filtering is counted
likewise. Sorted by departure, `limit`-capped with
`segments_found_named`/`truncated_named` carrying the truth.

Position honesty is in the payload
(`position_honesty_note`): map/trips segments are
scheduled/realtime trip legs between stops in the window, not
GPS vehicle positions. There is no vehicle id, occupancy, or
exact position in this rung, and `real_time: false` segments
are pure schedule — in the Berlin probe only 86 of 1011
segments carried `real_time: true`. Calling this "live vehicle
tracking" would be a lie; it is a windowed segment board with
realtime flags where feeds provide them.

### `transit_trip`

`GET /api/v6/trip?tripId=...` for one trip id (1..300 chars,
no whitespace, refused named otherwise; trip ids come from
departures/vehicles/route legs). Legs capped at 10 and
intermediate stops at 50 per leg, truncations named. Each leg
carries mode, route, headsign, agency, scheduled vs actual
start/end with `start_delay_s`, `real_time`, `scheduled`,
`cancelled`, and leg `alerts` normalised through the same
alert row builder. Each place (from/to/intermediate) carries
arrival/departure with scheduled counterparts, computed
delays, `track` vs `scheduled_track` (platform changes are
realtime information a departure board hides),
`arrival_timestamp_reason`/`departure_timestamp_reason`
(`PREDICTED`/`PROPAGATED`/`NO_RT_DATA` as observed live — the
difference between a measured prediction and a propagated
schedule offset), pickup/dropoff types, and cancellation.
Unknown or expired trip ids are rung failures, named as such;
trip ids are feed- and date-scoped, so a failure is never
proof the trip did not run.

### Passthrough on existing actions

`transit_route` legs and `transit_departures` rows now also
carry an `alerts` list (capped at 10) normalised through the
same builder, empty when the rung sent none. The existing
actions stay on their v1 rungs; if a feed attaches alerts
there they surface instead of being silently dropped, and the
empty list means "none attached to this leg/departure", with
the same coverage caveats as `transit_alerts`.

## Closed vocabularies

- Alert causes (GTFS-RT `Cause`): `UNKNOWN_CAUSE`,
  `OTHER_CAUSE`, `TECHNICAL_PROBLEM`, `STRIKE`,
  `DEMONSTRATION`, `ACCIDENT`, `HOLIDAY`, `WEATHER`,
  `MAINTENANCE`, `CONSTRUCTION`, `POLICE_ACTIVITY`,
  `MEDICAL_EMERGENCY`.
- Alert effects (GTFS-RT `Effect`): `NO_SERVICE`,
  `REDUCED_SERVICE`, `SIGNIFICANT_DELAYS`, `DETOUR`,
  `ADDITIONAL_SERVICE`, `MODIFIED_SERVICE`, `OTHER_EFFECT`,
  `UNKNOWN_EFFECT`, `STOP_MOVED`, `NO_EFFECT`,
  `ACCESSIBILITY_ISSUE`.
- Severities: `UNKNOWN_SEVERITY`, `INFO`, `WARNING`, `SEVERE`.
- Modes reuse the existing transit-mode vocabulary.

`status` now also lists `alert_causes`, `alert_effects`,
`alert_severities`, and the new caps (`alert_stops_sampled`,
`vehicle_radius_m`, `vehicle_window_minutes`).

## Caps refuse named, never clamp

- `limit` 1..25 everywhere (existing cap).
- Alerts area radius 50..5000; sampled stops fixed cap 5;
  departures scanned 25 (stop) / 10 per stop (area).
- Vehicles radius 50..3000; window 1..30 minutes.
- Trip id 1..300 chars, no whitespace; legs 10, stops 50.
- Alert text 1000 chars, periods 10, affected lists 10,
  passthrough alerts 10 — each truncation flagged in-band.
- Network rungs remain allowlist-host only
  (`api.transitous.org` was already allowlisted; no new host),
  size-capped at 1MB, timed out, one transient retry, and
  injectable for tests. One request per action except area
  alerts, which is bounded at 1 + 5 requests by construction.

## Plain words and endpoint parity

- `alerts at Amsterdam Centraal`, `disruptions at Gare du
  Nord` -> `transit_alerts` by stop name.
- `vehicles near 52.52, 13.405` -> `transit_vehicles`.
- `transit trip <trip_id>` -> `transit_trip`.
- HTTP: `GET/POST /v1/devon/route-place-chem` gains
  `route_name` and `trip_id` parameters and documented
  examples for all three actions; the handler passes them
  through with the same validation as the tool surface.

## Live proof (2026-12-26, keyless)

- No alerts endpoint: `/api/v1/alerts`, `/api/v1/map/alerts`,
  `/gtfsrt` variants all 404.
- Amsterdam Centraal v6 stoptimes: 89 alert attachments over
  25 departures (place-attached), causes dominated by
  `CONSTRUCTION` with 2027 impact windows — future alerts are
  real feed content and are reported as inactive/future, not
  hidden and not presented as current disruption.
- Paris Gare du Nord v6 stoptimes: 38 attachments; Paris plan:
  active RER B `TECHNICAL_PROBLEM`/`REDUCED_SERVICE` alert.
- Budapest plan: 21 attachments including `NO_SERVICE`
  replacement-bus and New Year's Eve service alerts with urls.
- Berlin map/trips: 1011 segments over a wide box (86
  realtime), 133 over a ~2km box at 15 minutes; modes BUS/
  TRAM/SUBWAY/METRO/REGIONAL_RAIL/COACH/HIGHSPEED_RAIL/
  NIGHT_RAIL observed.
- Berlin v6 trip: full leg with intermediate stops,
  `PREDICTED`/`PROPAGATED` timestamp reasons, track fields,
  scheduled vs realtime times.
- Severity: absent on 229/229 probed alerts; reported absent,
  never invented.

## What this does not claim

- Not a global alert feed: coverage is exactly the GTFS-RT/
  SIRI feeds Transitous aggregates, attached to scanned
  departures at sampled stops. Empty is a named empty over
  that scan, never proof of no disruption.
- Not GPS tracking: vehicles are windowed trip segments.
- Not occupancy, vehicle ids, or exact positions: not in the
  rung.
- Not alert history or subscriptions: point-in-time scans
  only; polling policy belongs to callers.
- Docs are delta-derived from the live probes above and the
  fixture tests; CI measurement on the exact head is the
  gate, and until it lands these numbers are probe evidence,
  not CI-proven pins. Census is unchanged by construction
  (same tool, more actions) and is verified by the registry
  measurement gate, not asserted here.
