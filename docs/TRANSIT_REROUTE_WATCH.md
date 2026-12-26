# Transit reroute watch (route_place_chem successor, stacked on PR #113)

This document describes `transit_reroute_watch`, one new action
on the existing `route_place_chem` tool (the atlas-lab
department from PR #74, extended by the transit/isochrone
successor PR #92, the realtime alerts/vehicles/trip successor
PR #106, and the disruption reroute successor PR #113). No new
tool is registered: the registry census is unchanged (1188
tools, pinned in `tests/registry_census.py`), because the
capability unit is the same organ gaining an action, not a new
organ. The action count goes 25 -> 26. The graph declaration
for `route_place_chem` gains one truthful output
(`geo.transit_reroute_watch`); the action is declared
`NET_OUT` in `action_capabilities`; `status`/`sources` remain
local reads and now also publish the watch event vocabulary,
the watch caps, and the delivery mode. Numbers in this
document are delta-derived from the stacked base (PR #113,
branch `anu/transit-reroute`) and the local test run; CI
measurement on the exact head is dispatched separately and,
until it lands, every count here is CI-unproven.

## What it answers

"Has my journey changed since I last checked — is the best
alternative different, has it slipped, was the route or trip I
am watching cancelled, is there a new alert, has it recovered
— and can I prove what this poll compared against?"

`transit_reroute` (PR #113) answers a single disruption
question at a single departure instant. A watch is the same
question asked repeatedly, and the hard part is not the
re-planning, it is the comparison: what exactly was true last
time, what exactly is true now, and which named changes cross
the caller's thresholds. This action makes that comparison a
first-class, receipted organ operation instead of leaving
every caller to diff two reroute payloads by hand and invent
their own change semantics.

## Caller-owned state, receipt-only delivery

The organ stores no watch state. There is no server-side
watch registry, no subscription table, no background poller,
and no push channel in this successor, and none is claimed:
every result carries `watch_state.owner = "caller"`,
`watch_state.persistence_claimed = false`, and
`delivery = "receipt_only_no_external_send"`. The caller
persists the `receipt` from one poll and passes it back as
`previous` on the next poll; the receipt is the entire watch
state. If the caller loses the receipt, the next poll is a
new baseline, named as such (`baseline_established`), never
silently treated as continuity. No email, message, webhook,
or other external send is made by this action, and the
receipt says so in-band so a downstream surface cannot
honestly present the result as a delivered notification.
Scheduling the polls (cron, heartbeat, user refresh) is the
caller's composition; this organ is the comparison primitive
such a scheduler calls.

## Inputs: the watch spec

The watch spec is the reroute spec plus thresholds and
watched identities. All of it is bound into the receipt hash,
so a spec change between polls is detectable
(`spec_changed_named`, `spec_changed_keys`) rather than
silently comparing unlike with unlike.

Journey (exactly as `transit_reroute`):

- Origin and destination, either as `points`
  (`lat,lon;lat,lon`, exactly two) or as place names resolved
  through the same Transitous geocode rung `transit_route`
  uses.
- `depart_at` — required, ISO8601 with a timezone (`Z` or
  `+HH:MM`). No defaulted "now": a change comparison needs
  an explicit departure instant, and a naive local time is
  refused named.
- `depart_window_end` — optional, ISO8601 with a timezone,
  must not precede `depart_at`, span capped at 48 hours
  (refused named beyond that, never clamped). Alternatives
  departing after the window end are counted
  (`alternatives_outside_window_named`) and are not eligible
  to be the watch best; if every alternative departs outside
  the window the best is null with
  `best_outside_window_named = true`, which is distinct from
  empty and from all-disrupted.
- `modes` — the closed transit-mode vocabulary, as before.
- `limit` — 1..10 alternatives, as before. The underlying
  reroute still requests the full MOTIS pool cap of 10
  itineraries regardless of `limit`.

Disruption filters (exactly as `transit_reroute`, all
optional, all comma-separated, each list capped at 20
entries, duplicates refused):

- `cancelled_trips` (trip ids, no whitespace, <= 300 chars),
  `cancelled_routes` (short/long name or route id, <= 100
  chars, case-insensitive), `cancelled_stops` (stop/parent
  id or exact name, <= 200 chars).
- `alert_severities` / `alert_effects` — the closed GTFS-RT
  vocabularies from PR #106.
- `delay_threshold_s` — integer 0..7200, default 300; the
  reroute scoring delay-risk threshold.
- `exclude_disrupted` — boolean, default true; false keeps
  hard-disrupted itineraries with the heavy named penalty
  instead of excluding them. Watch comparisons work in both
  modes: a watched cancellation is detected in the disrupted
  rows whether or not they were excluded, and the hit names
  `excluded_named` so the caller knows which happened.

Watch thresholds (new):

- `watch_delay_minutes` — integer 0..1440, default 10. The
  best alternative's maximum leg delay (realtime actual vs
  scheduled, as scored by `transit_reroute`) breaching this
  threshold fires `arrival_slipped` with trigger
  `delay_threshold`. A scheduled-only best has unknown delay,
  named (`delay_unknown_named`), never assumed punctual; an
  unknown delay does not fire the trigger.
- `arrival_slip_minutes` — integer 0..1440, default 5. The
  best arrival moving later than the previous best arrival
  by at least this many minutes fires `arrival_slipped`
  with trigger `arrival_slip`. Zero means any positive slip
  fires. An earlier arrival never fires it.
- `alert_severity_threshold` — one value from the closed
  severity vocabulary (`UNKNOWN_SEVERITY`, `INFO`,
  `WARNING`, `SEVERE`), default `WARNING`. A newly appeared
  alert at or above this rank fires `new_alert`. Absent
  severity ranks below `INFO` and is named
  (`severity_absent_named`), never defaulted upward to fire
  the event; new alerts under the floor are counted
  (`new_alerts_below_threshold_named`), not dropped silently.

Watched identities (new):

- `watched_routes` — comma-separated route short/long names
  or ids (<= 20, <= 100 chars each).
- `watched_trips` — comma-separated trip ids (<= 20, no
  whitespace, <= 300 chars each).
- The previous best alternative's routes and trips are
  watched implicitly: if the itinerary the caller was
  relying on is cancelled in this poll's pool, that is a
  `watched_cancelled` hit with
  `previous_best_matched_named = true` even if the caller
  named no watched routes.

## Inputs: the previous receipt or snapshot

`previous` accepts four shapes, as a dict or as a JSON
string (the HTTP surface carries it as a string; a POSTed
JSON object is re-serialised as JSON text by the endpoint,
never as a Python repr):

1. A watch receipt from an earlier poll (the normal case).
   Its `receipt_hash` is recomputed over
   spec + previous_hash + snapshot + event_names and a
   mismatch is refused named (`previous receipt hash
   mismatch...`) — a tampered or mismatched receipt is never
   compared against.
2. A whole previous `transit_reroute_watch` result; its
   embedded receipt is used and verified the same way.
3. A `transit_reroute` result; a snapshot is derived from
   its alternatives/excluded/baseline exactly as a watch
   poll derives one, labelled derived in provenance. This
   is the bootstrap path from a one-off reroute to a watch.
4. A bare snapshot object with `best` /
   `excluded_identities` (and optionally `alerts`,
   `excluded_rows`, `disrupted_rows`, `pool_rows`,
   `empty_named`, `all_disrupted_named`).

Caps refuse named, never clamp and never truncate: a
previous payload over 200,000 chars serialised, a snapshot
list over 200 entries, a 21-entry watched list, an unknown
severity threshold, a window over 48 hours, or a threshold
outside 0..1440 is a `bad_input` error naming the cap.
Timezone-aware times are required everywhere the caller
supplies a time: `depart_at`, `depart_window_end`, and a
bare snapshot's best arrival/departure must all carry a
timezone; a naive snapshot time is refused named rather than
reinterpreted. Feed times are data, not caller input: if
the feed's best arrival carries no timezone it is named
(`arrival_timezone_absent_named`) on the snapshot best, not
refused and not silently assumed.

## The snapshot and itinerary identity

Each poll derives a snapshot from the reroute result:

- `best` — the rank-1 alternative inside the depart window:
  identity hash, human label (route short names joined),
  routes, trip ids, departure, arrival, score, maximum leg
  delay, disrupted flag, rank. Null when there is no
  eligible alternative, with the reason named by the flags
  around it.
- `excluded_identities` / `excluded_rows` — the disrupted
  itineraries the filters excluded, by identity.
- `disrupted_rows` — every pool itinerary with hard
  disruption reasons (excluded or penalised), with reason
  kinds named per row.
- `pool_rows` — every itinerary MOTIS returned this poll,
  so watched presence/absence is checkable.
- `alerts` — deduped leg alerts across alternatives,
  excluded, and baseline, keyed by a hash of
  code/header/description/effect/severity, with severity
  (or its named absence), effect, and header carried.
- `empty_named`, `all_disrupted_named`,
  `pool_itineraries_named`, and the baseline identity and
  arrival from the reroute.

Itinerary identity is a sha256 over the leg sequence (mode,
route short name, route id, trip id, scheduled start, from
and to stop identity). Two polls returning the same service
produce the same identity even if realtime predictions move;
a different trip, a different route, or a retimed scheduled
departure is a different identity and therefore a
`best_changed`. Snapshot rows carry provenance without a
retrieval timestamp, deliberately: the snapshot is hashed
into the receipt, and identical polls must hash identically.
The full `current_reroute` payload in the same result keeps
the usual timed provenance on every row.

## Change events

`events` is a list of named event rows, each with detail and
provenance; `event_names` is the flat vocabulary list;
`change_detected` is false only for a lone `no_change` or
`baseline_established`.

- `baseline_established` — no comparable previous snapshot
  (first poll, or previous absent). This receipt is the
  baseline the caller stores. It is never dressed up as
  `no_change`: nothing was compared.
- `best_changed` — the best identity differs from the
  previous best identity, including transitions to or from
  no best (empty, all-disrupted, outside-window). Both
  bests and both polls' empty/all-disrupted flags are
  carried on the event row.
- `arrival_slipped` — best arrival slipped by at least
  `arrival_slip_minutes`, and/or the best's maximum leg
  delay newly breached `watch_delay_minutes`. Triggers are
  named separately (`arrival_slip`, `delay_threshold`) with
  the measured slip/delay and the thresholds, so a caller
  can tell a timetable slip from a realtime delay breach.
  A delay that was already breaching last poll does not
  re-fire every poll.
- `watched_cancelled` — a watched route/trip, or the
  previous best itinerary, is present in this poll's pool
  with a cancellation reason (`leg_cancelled_by_feed`,
  `cancelled_trip`, `cancelled_route`, `cancelled_stop`).
  Hits name the matched watched values, the reason kinds,
  and whether the itinerary was excluded or merely
  penalised. Crucially, absence from the pool is not a
  cancellation: MOTIS returns at most 10 itineraries, so a
  watched service can fall out of the pool without being
  cancelled. Absence is reported per watched value in
  `watched_status` as `absent_from_pool_named` with
  `absence_is_not_cancellation_named = true`, and never
  fires this event. No cancellation is invented.
- `new_alert` — alert keys present this poll that were not
  in the previous snapshot, at or above the severity
  threshold. The firing alert rows are carried in full.
- `recovered` — the previous poll was empty,
  all-disrupted, rung-down, or its best was delay-breaching,
  and this poll has a best that is not delay-breaching.
  Recovery can co-fire with `best_changed`; both are named
  truthfully rather than collapsed.
- `no_change` — a previous snapshot was compared and no
  event fired. The row names the unchanged best identity,
  arrival, and score, whether the excluded set is unchanged,
  and how many new alerts fell below the severity floor.
  `no_change` is only ever emitted after a real comparison.
- `rung_down` — the reroute rung failed this poll (plan
  request failure, or origin/destination geocode failure
  for named journeys). This is its own named state, distinct
  from empty and from all-disrupted: `rung_down_named` is
  true, `rung_error_named` carries the failure, the current
  snapshot and reroute are null, `comparison_claimed_named`
  is false, `no_change` is never emitted, and the previous
  best is carried named so the caller can see what remains
  unrefreshed. The receipt still binds spec + previous +
  the null current snapshot + the `rung_down` event, so the
  next poll can chain from it and a subsequent successful
  poll fires `recovered`. The action returns `ok = true`
  with the event, because a polling caller needs the named
  state, not an exception; bad input is still `bad_input`
  and is validated before any rung is touched.

Empty pool (`empty_named`), all-disrupted
(`all_disrupted_named`), best-outside-window
(`best_outside_window_named`), and rung-down
(`rung_down_named`) are four distinct named states. None of
them invents service, and the coverage note in every result
repeats the pool-cap honesty from PR #113: alternatives are
filtered and scored locally over the itineraries MOTIS
returned, a clean alternative outside the pool is invisible,
absence is not cancellation, and empty is not proof no
service exists.

## The receipt

`receipt` is the caller-owned state token:

- `receipt_version` (1) and `kind`
  (`transit_reroute_watch_receipt`).
- `spec` — the full canonical watch spec this poll ran.
- `previous_hash` — sha256 of the exact previous object the
  caller supplied (null on a baseline poll), so the chain
  of polls is auditable link by link.
- `snapshot` — this poll's derived snapshot (null on
  rung-down).
- `event_names` — the events this poll emitted.
- `rung_down_named`, `issued_at_epoch`, `delivery`
  (`receipt_only_no_external_send`), `watch_state_owner`
  (`caller`), `persistence_claimed` (false).
- `receipt_hash` — sha256 over the canonical JSON of
  spec + previous_hash + snapshot + event_names.
  `issued_at_epoch` is outside the hash, so the hash binds
  content, not wall-clock. The next poll verifies this hash
  before comparing, as described above.

## Surfaces

- Tool action: `transit_reroute_watch` on
  `route_place_chem`, declared `NET_OUT`, graph output
  `geo.transit_reroute_watch`, parameters and examples
  declared in `register()` alongside the reroute ones.
- Plain words: "watch reroute from Berlin Hauptbahnhof to
  Alexanderplatz avoiding route S5", "monitor transit from
  A to B", and "watch route S5 from Berlin Hauptbahnhof to
  Alexanderplatz" (the last sets `watched_routes`). Plain
  words carry the journey; `depart_at`,
  `depart_window_end`, `previous`, watched lists, and
  disruption filters travel alongside `ask` as explicit
  parameters and are passed through, because a receipt does
  not belong inside a sentence.
- HTTP endpoint parity:
  `GET|POST /v1/devon/route-place-chem?action=transit_reroute_watch&origin=...&destination=...&depart_at=...&depart_window_end=...&watched_routes=S5&watch_delay_minutes=10&arrival_slip_minutes=5&alert_severity_threshold=WARNING&previous=RECEIPT_JSON`
  plus every reroute disruption parameter. The catalog
  example and the POST field list name the watch parameters;
  a POSTed previous receipt object is serialised as JSON
  text by the handler.
- `status` publishes the action, the watch event
  vocabulary, the delivery mode, and the watch caps;
  `sources` publishes the watch source line.

## Tests

Injected fixtures only; no test touches the network. The
watch fixture is a three-itinerary MOTIS pool (U2 best, S5
with a severe no-service alert, M5 later) whose state flips
between polls: base, U2 feed-cancelled, U2 slipped 720s
realtime, a new WARNING alert, a new INFO alert, empty, and
rung-down. Eight new tests cover: baseline establishment,
identical-poll `no_change`, receipt hash binding and
tampered-receipt refusal, bootstrap from a bare reroute
result, `watched_cancelled` with previous-best matching,
absent-from-pool honesty, `arrival_slipped` triggers and
threshold suppression, `new_alert` severity floor and
below-threshold counting, `recovered` after empty,
empty/all-disrupted/best-changed distinctness, `rung_down`
distinctness and recovery chaining, cap/vocabulary/window/
timezone/previous-shape refusals, and plain-words/status/
sources/docs/endpoint/graph parity. The prior suite
(37 tests through PR #113) runs unchanged alongside; the
measurement workflow already gate-wires
`tests/test_route_place_chem.py` and `nomorals/**/*.py` in
both `measurement.yml` paths and the shared measurement
job, so no workflow edit is needed for this successor — the
gate wiring is inherited, and the exact-head measurement
dispatch is the proof, not this paragraph.

## Recount (delta-derived, CI-unproven until measurement)

- Tools: 1188 -> 1188 (no new tool; census unchanged).
- Actions on `route_place_chem`: 25 -> 26.
- Graph outputs: +1 (`geo.transit_reroute_watch`).
- New caps: depart window 48h, watch thresholds 0..1440
  minutes, previous payload 200,000 chars, snapshot lists
  200 entries; inherited caps unchanged (pool 10, disruption
  and watched lists 20, delay threshold 0..7200s).
- Files: `nomorals/tools/route_place_chem.py`,
  `nomorals/api/devon_endpoints.py`,
  `tests/test_route_place_chem.py`, and this document.

## Owed

Exact-head registry measurement on this successor's head;
Breaker and seam review on the exact head; rebase and
recount if PR #113 or anything below it in the stack
(#74 -> #92 -> #106 -> #113) moves. A scheduler/persistence
composition (who polls, where receipts live, how a human is
notified) is a separate successor decision and is not
claimed here. No merge — stacked successor only.
