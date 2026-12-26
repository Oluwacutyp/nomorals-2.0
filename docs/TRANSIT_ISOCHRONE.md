# Transit + isochrone/reachability (route_place_chem successor)

This document describes the transit and isochrone/reachability
actions added to the existing `route_place_chem` tool (the
atlas-lab department from PR #74). No new tool is registered:
the registry census is unchanged (1188 tools, declared
needs-brain split unchanged, graph declared counts unchanged),
because the capability unit is the same organ gaining actions,
not a new organ. The graph declaration for `route_place_chem`
gains truthful outputs (`geo.transit_itinerary`,
`geo.transit_stop`, `geo.departure`, `geo.isochrone`,
`geo.reachability`) and every new action is declared
`NET_OUT` in `action_capabilities`; `status`/`sources` remain
local reads.

## Why these rungs

Public transit needs timetable data. The keyless rung that
actually answered live probes on 2026-12-25 is Transitous,
a public MOTIS instance aggregating GTFS feeds:

- `GET https://api.transitous.org/api/v1/plan` — itineraries.
  Berlin Hauptbahnhof (52.5251, 13.3694) to Alexanderplatz
  area (52.5200, 13.4050) at 2026-12-28T10:00:00Z returned
  7 itineraries; the first was WALK + METRO S5 (S-Bahn Berlin
  GmbH, headsign S Strausberg Nord, intermediate stop
  S+U Friedrichstr. Bhf) + WALK, 720 s, 0 transfers. The
  second was WALK + SUBWAY U5 (Berliner Verkehrsbetriebe).
  `detailedLegs=false` shrinks the payload from ~146 KB to
  ~51 KB and is always sent; `transitModes=SUBWAY` and
  `transitModes=BUS` were both honoured server-side.
- `GET /api/v1/map/stops?min=lat,lon&max=lat,lon` — stops in
  a bounding box with modes, timezone, description.
- `GET /api/v1/stoptimes?stopId=…&time=…&n=…` — departure
  board; probed stop `de-VBB_de:11000:900100515::5` returned
  TRAM M5 and BUS 100 departures with scheduled times,
  `realTime=false`, agency, headsign, trip endpoints.
- `GET /api/v1/geocode?text=…` — stop/place search; prefers
  `type=STOP` rows for departure boards.

Coverage is GTFS-feed dependent and that is stated on every
transit answer (`coverage_note`). A Lagos plan probe returned
200 with zero itineraries and a Lagos stops probe returned an
empty list: both are named empties (`empty_named=true`), never
presented as proof that no transit exists there. Where no
feed exists the organ says so; it does not invent buses.

Isochrones have no equally reliable keyless rung: the public
Valhalla demo (`valhalla1.openstreetmap.de/isochrone` and
`/route` multimodal) timed out on two live probes on
2026-12-25. Rather than claim a rung that did not answer, the
isochrone action is a deterministic local computation over
one OSRM table request (the same FOSSGIS demo rung the route
and matrix actions already use, live-probed: a foot table
from Alexanderplatz returned durations/distances for sampled
points). The method string on every answer says exactly what
was computed: sampled-grid durations plus a convex hull of
reachable cell centres, not a network polygon.

## Actions

### transit_route

Inputs: `points="lat,lon;lat,lon"` (exactly two) or
`origin`/`destination` place or stop names (resolved through
Transitous geocode, so stop names resolve as stops),
`depart_at` ISO8601 with timezone (naive times are refused:
a local time without an offset is ambiguous), `modes`
comma-separated from the closed vocabulary
`BUS,TRAM,SUBWAY,METRO,SUBURBAN,REGIONAL_RAIL,LONG_DISTANCE,
HIGHSPEED_RAIL,NIGHT_RAIL,COACH,FERRY,CABLE_CAR,GONDOLA,
FUNICULAR,AERIAL_LIFT` (passed to MOTIS as `transitModes`;
walking access/egress legs are always allowed), `limit`
1..10 itineraries (above 10 refused named, never clamped).

Output: origin/destination with resolved names and
coordinates, `depart_at` normalised to UTC, itinerary count,
`itineraries_returned_by_rung_named` (so slicing is visible),
and per itinerary: duration, transfers, start/end, and legs.
Each leg carries mode, route short/long name, headsign,
agency, start/end, scheduled start/end, duration, distance
(null for transit legs where MOTIS does not state one — kept
null, not estimated), `real_time` and `cancelled` flags,
from/to place rows (name, stop id, parent id, coordinates,
timezone, track, scheduled track, modes, vertex type),
intermediate stops capped at 25 with
`intermediate_stops_truncated_named`, and provenance. Every
row — itinerary, leg, place, intermediate stop — carries its
own provenance object naming the organ, action, source rung,
and retrieval time. Scheduled versus real-time is never
blurred: provenance notes that times are scheduled unless a
leg carries `real_time=true`.

### transit_stops

Inputs: `latitude`/`longitude` (or `query` place name,
geocoded through Nominatim first), `radius_m` 50..20000,
optional `modes`, `limit` 1..25. The bounding box sent to
MOTIS is derived from the radius with a latitude-corrected
longitude span (cosine floored so polar points cannot divide
by ~0); rows are then haversine-filtered to the actual
radius, so bbox corners outside the circle are excluded and
counted in `outside_radius_filtered_named`. Mode filtering
is counted in `mode_filtered_named`; truncation is counted
in `stops_within_radius_named` plus `truncated_named`.
Results are distance-sorted and each carries distance,
description, modes, timezone, stop/parent ids, provenance.

### transit_departures

Inputs: `stop_id` (a Transitous stop id, ≤200 chars, no
whitespace) or `query` stop name (Transitous geocode,
STOP rows preferred over PLACE rows), `depart_at`,
optional `modes`, `limit` 1..25. Output rows: mode, route
short/long name, headsign, agency, departure and scheduled
departure, arrival, `real_time`, `cancelled` (leg or trip
cancellation), wheelchair/bike flags as stated by the feed,
the place row, trip origin/destination names, provenance.
Mode-filtered rows are counted; an empty board is a named
empty with the coverage note.

### isochrone

Inputs: point or `query` name, `profile` car/foot/bike,
`contours` comma-separated minutes (1..4 values, each
1..120, strictly increasing; default `15,30`), `radius_m`
100..20000 (grid half-extent; default 2000), `grid` odd
5/7/9/11 (default 9, so a centre cell exists; even grids and
grids above 11 are refused named — 11×11=121 cells keeps the
single table request URL and response bounded).

Method, exactly as labelled in the answer: a square grid of
cell centres is laid over the point with spacing
`2*radius_m/(grid-1)` metres (latitude/longitude steps via
111320 m per degree, longitude cosine-corrected). One OSRM
table request (`sources=0`, duration+distance annotations)
returns the modelled duration from the centre to every cell.
A cell is inside a contour when its duration is at most the
contour minutes. Per contour the answer carries reachable
cell count, grid cell count, reachable fraction, an area
estimate (`reachable_cells × spacing²`, in km² — a
cell-count estimate, named as such), maximum straight-line
distance of a reachable cell, compass-sector extents (max
reachable straight distance in each of N/NE/E/SE/S/SW/W/NW,
so asymmetry — a river, a motorway, a missing bridge — is
visible in numbers), and a closed convex-hull ring
`[lon, lat]` over reachable cell centres computed locally
with the monotone-chain algorithm. All cells are returned
with duration, route distance, straight distance, the
contours each cell is within, and provenance; unreachable
cells (null duration) are counted in
`unreachable_cells_named`, never dropped silently.

Honesty limits, stated in the method string: the hull is a
convex hull of sampled centres, so it can include
unreachable pockets (concavities are filled); the grid
resolution bounds precision (spacing is reported); durations
are OSRM free-flow model estimates, not live traffic; and a
contour larger than the grid extent saturates at the grid
edge — raise `radius_m` for larger contours. This is a
reachability measurement with named error shape, not a
cartographic polygon, and it never claims otherwise.

### reachable

Composition of the existing places and matrix rungs: places
of a closed-vocabulary `category` within `radius_m`
straight-line (Overpass, up to 25 candidates) are priced
with one OSRM table request from the point; rows whose
route duration fits `minutes` (1..120) by `profile`
car/foot/bike are returned duration-sorted with
`route_duration_s`, `route_distance_m`, `within_minutes`,
and reachable provenance replacing the places provenance.
Counts are explicit: `candidates_considered_named`,
`beyond_minutes_filtered_named`, `unreachable_named`,
`reachable_named`, `truncated_named`. The straight-line
radius bounds the candidate set and that bound is stated in
the answer note: a place just outside `radius_m` that is
fast by road is not considered, so widen the radius when
the window is generous. Zero candidates is a named empty
and no table request is made.

## Plain words

The `ask` action parses, before the generic route/places
patterns so transit phrasing wins:

- `transit from Berlin Hauptbahnhof to Alexanderplatz`
  (also `public transport|train|bus|tram|metro|subway from
  X to Y`) → `transit_route`
- `departures from Alexanderplatz` /
  `next departures at Alexanderplatz` →
  `transit_departures`
- `bus stops near 52.52, 13.405` (transit/train/tram too)
  → `transit_stops`
- `isochrone 15,30 minutes walk from 52.52, 13.405` and
  `what can i reach in 30 minutes walking from 52.52,
  13.405` → `isochrone` with profile from the mode word
- `pharmacies within 15 minutes walk from 6.52, 3.38`
  (optional `reachable` before `within`) → `reachable`,
  category singularised against the closed vocabulary

Unparseable asks return the named bad-input error listing
examples including the new forms.

## HTTP surface

`GET|POST /v1/devon/route-place-chem` gains the parameters
`depart_at`, `stop_id`, `minutes`, `contours`, `modes`,
`grid` alongside the existing set; the catalog strings name
the new actions with worked examples. Bad input maps to
400, rung failure to 502, exactly as the existing actions.
No new route is registered, so endpoint-count honesty gates
are untouched.

## Caps and failure shape

Caps refuse named, never clamp: itineraries 10, contours 4
values of 1..120 strictly increasing minutes, grid odd
5..11, radius 50..20000 (100..20000 for isochrone), limit
1..25, query/stop-id length bounds, closed mode and
category vocabularies, timezone-required departure times.
Network access stays allowlist-host only
(`api.transitous.org` joins the existing OSM/OSRM/PubChem
hosts), 1 MB response cap, redirect-to-non-rung refused,
one request per action except the documented compositions
(name resolution, reachable), plus exactly one retry on a
transient connection failure (demo rungs close connections
under load, live-observed 2026-12-25; HTTP status answers
are never retried, they are answers). Rung failures return
`error_kind=rung_failed` with the cause; shape violations
from a rung (non-list stops, table duration count mismatch,
non-Ok OSRM code) raise into the same named failure rather
than producing partial invented rows.

## Composition and graph truth

Declared graph outputs now include the five new geo types;
inputs remain `geo.point`, `text.query`, `chem.formula`
(departure time and modes ride the query/parameter surface,
not a new typed input the graph cannot yet chain). Cost and
latency remain `network`+`local` because isochrone/reachable
are local computation over one network table and transit is
network; idempotency stays true (all actions are reads);
surfaces stay brain+http, and both surfaces expose every
action with the same parameters. A planner can chain
`transit_stops` → `transit_departures` via stop ids, and
`geocode` → `isochrone`/`reachable` via coordinates; those
chains are real because the ids and coordinates are carried
in the rows.

## Testing and live proof

Unit tests inject rung fakes shaped from the live probes
(MOTIS plan/stops/stoptimes/geocode payloads, OSRM table
durations computed from grid geometry) and cover: itinerary
leg/intermediate-stop shape, name resolution with timezone
normalisation, every cap refusal, radius and mode filtering
counts, departures by id and by name, isochrone hull closure
and contour monotonicity, sector keys, reachable minute
filtering, plain-word parsing for all five forms, status/
sources vocabulary, and this document exceeding 10 KB. The
test file is already wired into the registry measurement
workflow from PR #74, so the gate runs it on the exact head;
no workflow change was needed and none was made. Live proof
is recorded in the pull request: real Transitous plan,
stops, and departures answers for Berlin, a real OSRM-table
isochrone, and the honest Lagos empty/coverage behaviour.
