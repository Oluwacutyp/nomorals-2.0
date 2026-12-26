# Transit disruption reroute (route_place_chem successor, stacked on PR #106)

This document describes `transit_reroute`, one new action on the
existing `route_place_chem` tool (the atlas-lab department from
PR #74, extended by the transit/isochrone successor PR #92 and
the realtime alerts/vehicles/trip successor PR #106). No new
tool is registered: the registry census is unchanged (1188
tools), because the capability unit is the same organ gaining
an action, not a new organ. The action count goes 24 -> 25.
The graph declaration for `route_place_chem` gains one truthful
output (`geo.transit_reroute`); the action is declared `NET_OUT`
in `action_capabilities`; `status`/`sources` remain local
reads. Numbers in this document are delta-derived from the
stacked base and the local test run; CI measurement on the
exact head is dispatched separately and, until it lands, every
count here is CI-unproven.

## What it answers

"My train/route/stop is cancelled or disrupted — what else gets
me there, what does it cost against the original plan, and why
was each alternative ranked where it was?"

Inputs:

- Origin and destination, either as `points`
  (`lat,lon;lat,lon`, exactly two) or as place names resolved
  through the same Transitous geocode rung `transit_route`
  uses.
- `depart_at` — required, ISO8601 with a timezone (`Z` or
  `+HH:MM`). Unlike the other transit actions there is no
  defaulted "now": a disruption decision needs an explicit
  departure instant, and a naive local time is refused named.
- Disruption inputs, all optional, all comma-separated:
  - `cancelled_trips` — trip ids (no whitespace, <= 300 chars
    each, <= 20 entries).
  - `cancelled_routes` — route short names, long names, or
    route ids, matched case-insensitively (<= 100 chars each,
    <= 20 entries).
  - `cancelled_stops` — stop ids, parent ids, or stop names,
    matched case-insensitively against every leg's from/to and
    intermediate stops (<= 200 chars each, <= 20 entries).
  - `alert_severities` — closed GTFS-RT severity vocabulary
    (`UNKNOWN_SEVERITY`, `INFO`, `WARNING`, `SEVERE`).
  - `alert_effects` — closed GTFS-RT effect vocabulary
    (`NO_SERVICE`, `REDUCED_SERVICE`, `SIGNIFICANT_DELAYS`,
    `DETOUR`, `ADDITIONAL_SERVICE`, `MODIFIED_SERVICE`,
    `OTHER_EFFECT`, `UNKNOWN_EFFECT`, `STOP_MOVED`,
    `NO_EFFECT`, `ACCESSIBILITY_ISSUE`).
  - `delay_threshold_s` — integer 0..7200, default 300.
  - `exclude_disrupted` — boolean, default true (see below).
  - `modes` and `limit` behave exactly as in `transit_route`
    (closed mode vocabulary; limit 1..10 alternatives).

Caps refuse named, never clamp and never truncate: a 21-entry
cancellation list, a repeated entry, an unknown severity or
effect, an out-of-range threshold, or a limit above 10 is a
`bad_input` error naming the cap, not a silently shortened
request. This matches the organ-wide rule from PR #74 onward.

## How it plans: one MOTIS pool, local filtering

`transit_reroute` makes exactly one plan request through the
existing `transit_route` rung (Transitous MOTIS
`GET /api/v1/plan`, allowlist host `api.transitous.org`,
size-capped, timed out, injectable for tests) and asks for the
full pool cap of 10 itineraries regardless of the caller's
`limit`, so ranking has material to work with. No second MOTIS
client exists and no exclusion list is sent upstream: MOTIS
plan through this organ takes origin, destination, time, and
modes, so disruption filtering and scoring are local, derived,
and labelled derived in provenance.

That shape has a named coverage gap, repeated in every
result's `coverage_note`: a clean alternative MOTIS did not
return in the pool is invisible here. The pool size actually
returned (`pool_itineraries_named`,
`pool_returned_by_rung_named`, `pool_cap_named`) is reported so
a thin pool is visible as a thin pool, not mistaken for a thin
network. Transitous coverage is GTFS-feed dependent; an empty
pool is not proof no transit exists, and alerts are feed
attachments whose absence is not proof of no disruption —
the same honesty rules PR #106 established for
`transit_alerts`, applied to rerouting.

To make trip/route matching real rather than name-guessing,
`transit_route` leg rows now also carry `trip_id`,
`route_id`, and `trip_short_name` from the plan leg (additive;
existing consumers are unaffected), plus
`alerts_truncated_named`, and leg alerts are evaluated for
`active_at_depart_at` against the requested departure instead
of always reporting unknown.

## Hard disruption vs soft penalty

A leg is hard-disrupted, with each reason named, when:

- the feed marks the leg `cancelled`
  (`leg_cancelled_by_feed`);
- its `trip_id` is in `cancelled_trips` (`cancelled_trip`);
- its route short name, long name, or route id matches
  `cancelled_routes` (`cancelled_route`);
- any from/to/intermediate stop id, parent id, or name
  matches `cancelled_stops` (`cancelled_stop`);
- an attached alert's severity is in `alert_severities`
  (`alert_severity_filter`, header carried); or
- an attached alert's effect is in `alert_effects`
  (`alert_effect_filter`, header carried).

Alert filters only hard-match when the caller supplied them.
Feeds attach many alerts to many legs (PR #106 observed 89
attachments over 25 Amsterdam departures, mostly future
construction), so treating every alerted leg as excluded by
default would empty most pools and lie about why. Unfiltered
alerts are a soft score penalty instead (below). Severity is
frequently absent in live feeds; an absent severity is named
(`severity_absent_named`, from PR #106) and penalised at the
unknown rate, never defaulted to `INFO`, and it cannot match a
severity filter because there is no severity to match.

With `exclude_disrupted=true` (default), itineraries with any
hard-disrupted leg are removed from the alternatives and
returned in full under `excluded` with per-leg reasons, so the
caller sees exactly what was thrown away and why. With
`exclude_disrupted=false`, they stay in the ranking but carry
a heavy named penalty (3600 equivalent seconds per disrupted
leg, `hard_disruption_penalty_s`) — penalised, never silently
kept at face value. Either way nothing is dropped without a
named trace.

## Scoring: transparent equivalent seconds

Every pool itinerary is scored, disrupted or not, so the
baseline and the alternatives are comparable. Lower is
better. The score is derived locally; the weights ship in
every result as `scoring_weights` so a ranking can be argued
with, not just accepted:

- Base: elapsed seconds from `depart_at` to arrival (so a
  later departure that arrives later costs what it costs),
  falling back to itinerary duration when an arrival time is
  missing; both are reported (`elapsed_to_arrival_s`,
  `duration_s`, `arrival`, `departure`).
- Transfers: 300 s each.
- Walking: walking legs contribute their distance and
  duration (`walking_distance_m`, `walking_duration_s`) plus
  a penalty of 0.5 x walking duration on top of the elapsed
  time walking already consumes — walking is effort, not just
  time.
- Delay risk: for realtime legs, delay is actual minus
  scheduled start/end (the same `_delay_s` derivation as
  PR #106); a leg at or over `delay_threshold_s` (and
  actually delayed) adds 300 s plus the excess over the
  threshold. This is risk beyond the arrival time, which
  already includes the delay — a badly delayed leg is also a
  leg whose prediction may slip further and whose connections
  are fragile. `max_leg_delay_s` is reported; a realtime leg
  with no scheduled counterpart counts in
  `delay_unknown_realtime_legs_named` rather than being
  assumed on time.
- Alerts: per attached alert, severity penalty (`SEVERE`
  900, `WARNING` 450, `INFO` 120, unknown/absent 300) plus an
  effect bonus (`NO_SERVICE` 900, `SIGNIFICANT_DELAYS` 450,
  `REDUCED_SERVICE` 300, `DETOUR` 180), capped at 1800 s per
  itinerary so attachment spam cannot dominate a ranking.
- Scheduled-only risk: 60 s per non-walk leg without
  realtime data. Scheduled and realtime are distinguished on
  every row (`real_time_legs_named`,
  `scheduled_only_legs_named`, `time_basis`): a timetable-only
  leg's delay is unknown, and unknown is priced as risk,
  never presented as punctuality.

Ranking is by score, then arrival, then pool order — fully
deterministic for a given pool. Each alternative carries its
`rank`, its full itinerary (legs with provenance, as in
`transit_route`), its disrupted legs if any, and its complete
score breakdown with provenance. Provenance is on every row:
pool rows, score rows, disrupted-leg rows, the baseline, and
the delta.

## Baseline and delta

The baseline is defined, not implied: the earliest-arrival
itinerary in the unfiltered pool (ties broken by shorter
duration, then pool order), whether or not it is disrupted.
It is returned in full with its own disrupted legs and score.
`baseline_vs_reroute_delta` compares the top-ranked
alternative against it: `arrival_delta_s`,
`duration_delta_s`, `elapsed_to_arrival_delta_s`,
`transfers_delta`, `walking_distance_delta_m`,
`walking_duration_delta_s`, `score_delta_s`, and
`disruption_penalty_delta_s`. Positive means the reroute
costs more than the original earliest plan. When the baseline
itself survives the disruption inputs and ranks first,
`best_is_baseline_named` is true and the deltas are zero —
"no reroute needed" is a stated result, not an absence of
one. When there is no alternative, the delta is null and the
reason is in the counts below, not hidden.

## Empty and all-disrupted honesty

Three distinct states, never conflated:

- `empty_named` — MOTIS returned no itineraries at all.
  `baseline` is null, alternatives empty. This is a statement
  about the feed pool for that departure, not proof no
  service exists.
- `all_disrupted_named` — the pool was non-empty but every
  itinerary was hard-disrupted and excluded. The excluded
  itineraries are returned with reasons so the caller can see
  what the network offered and why none of it survives their
  inputs. No service is invented to fill the gap.
- A normal result — alternatives ranked, excluded named,
  delta computed.

A rung failure (network, non-object plan response, geocode
finding nothing for a named end) is `rung_failed` with the
failure named, exactly as in the rest of the organ; it is
never dressed up as an empty result.

## Surfaces

- Tool: `route_place_chem` action `transit_reroute`, with the
  parameters above declared in the registry parameter list,
  an example in the tool examples, and `NET_OUT` capability.
- Plain words (`ask`): "reroute from Berlin Hauptbahnhof to
  Alexanderplatz avoiding route S5", "alternative transit
  from A to B if stop Friedrichstr is cancelled", "transit
  reroute from A to B avoiding trip trip-S5". The avoiding
  clause maps to `cancelled_routes` / `cancelled_stops` /
  `cancelled_trips`. Plain words cannot carry a departure
  instant, so an `ask` reroute without an explicit
  `depart_at` parameter is refused named rather than planned
  against a guessed now — the same timezone rule as the
  structured action.
- HTTP endpoint parity: `GET|POST /v1/devon/route-place-chem`
  accepts `action=transit_reroute` with `origin`,
  `destination` (or `points`), `depart_at`,
  `cancelled_trips`, `cancelled_routes`, `cancelled_stops`,
  `delay_threshold_s`, `alert_severities`, `alert_effects`,
  and `exclude_disrupted`, and the endpoint catalog carries a
  worked example. Bad input is HTTP 400, rung failure 502, as
  with every other action on this endpoint.
- Graph: outputs gain `geo.transit_reroute`; inputs, cost,
  latency, idempotency, and surfaces are unchanged.

## Tests

Injected-fixture tests (no network) cover: ranking with a
feed-cancelled earliest baseline, a cancelled-trip exclusion,
scheduled-only vs realtime delay risk, walking and transfer
penalties, baseline delta arithmetic; route, stop, severity,
and effect filters including the all-disrupted state;
penalise-instead-of-exclude mode; the empty pool; cap,
vocabulary, duplicate, whitespace-id, and timezone refusals;
and plain-words parsing plus status/sources/docs presence.
Live proof through the organ against Transitous is attempted
separately and reported with the exact query; if the rung is
down at probe time that is named as rung-down, not converted
into a fixture claim.

## Known gaps, named

- Alternatives are bounded by the returned pool (<= 10). A
  second plan query at a shifted departure, or per-mode pool
  widening, would find more alternatives at the cost of more
  requests against a community rung; that is a successor
  decision, not silently assumed here.
- Stop matching by name is exact (case-insensitive), not
  fuzzy: "Friedrichstr" does not match
  "S+U Friedrichstr. Bhf (Berlin)". Stop ids are the precise
  input; names are a convenience with exact semantics.
- Alert penalties use severity/effect only; impact-period
  activity at departure is carried on each alert row
  (`active_at_depart_at`) for the caller, but an inactive
  future alert still draws the soft penalty. Weighting by
  activity is a defensible successor refinement.
- The score weights are judgement, declared in every result
  precisely so they can be challenged and tuned; they are
  not measured constants and are not presented as such.
