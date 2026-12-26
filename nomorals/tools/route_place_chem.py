"""Routing/places depth + chemistry/constants: the atlas-lab department.

Main already had an internal maps geocode federation
(``nomorals.maps``: local gazetteer, then Nominatim/Overpass) but no
Devon tool or HTTP surface for routing, places, or reverse depth,
and no chemistry at all: no periodic table, no compound lookup, no
molar mass, no physical constants, no unit conversion organ. This
organ is that department, composed from keyless public rungs plus
local tables, provenance on every row, rung-down named, never
invented:

- ``status`` / ``sources`` — rung vocabulary, caps, no network.
- ``geocode`` — Nominatim search: display name, coordinates, type,
  importance, bounding box, structured address.
- ``reverse`` — Nominatim reverse at a zoom, structured address.
- ``places`` — Overpass around-search over a closed category
  vocabulary (cafe, pharmacy, fuel, ...), distance-sorted, OSM ids
  and tags carried; zero results is a named empty, not an error.
- ``route`` — OSRM/FOSSGIS car/foot/bike routing between 2..8
  points (coordinates or place names geocoded first): distance,
  duration, legs, turn steps with road names, waypoint snap
  distance. Demo-server limits named in provenance.
- ``matrix`` — duration/distance table from up to 8 origins to up
  to 8 destinations; unreachable pairs are null, named.
- ``nearest`` — snap a point to the nearest routable road segment.
- ``transit_route`` — public-transit itineraries (Transitous /
  MOTIS over GTFS feeds, keyless): legs with mode, route, headsign,
  agency, scheduled vs real-time flags, intermediate stops,
  transfers. Feed-dependent coverage named; empty is not proof no
  transit exists.
- ``transit_stops`` — transit stops within a radius, distance
  sorted, modes carried, truncation/filter counts named.
- ``transit_departures`` — departure board for a stop id or stop
  name: route, headsign, agency, scheduled vs real-time,
  cancellations.
- ``transit_alerts`` — GTFS-RT service alerts affecting a stop
  (id/name) or an area (nearest sampled stops): cause/effect/
  severity closed vocabularies, impact/communication periods,
  active-at-departure honesty, deduped with affected routes.
  MOTIS has no standalone alerts endpoint; alerts are composed
  from v6 stoptimes attachments, and empty is never proof no
  alerts exist.
- ``transit_vehicles`` — trip segments in a radius/window
  (MOTIS map/trips): mode, route, scheduled vs realtime delays.
  Honestly segments between stops, not GPS vehicle positions.
- ``transit_trip`` — one trip by id (MOTIS v6 trip): legs,
  intermediate stops with scheduled vs predicted times, delays,
  track changes, cancellations, leg alerts.
- ``transit_reroute`` — disruption reroute over the same MOTIS
  plan pool as ``transit_route``: cancelled trip/route/stop
  inputs, a delay threshold, and alert severity/effect filters
  hard-exclude or penalise disrupted legs (named per leg),
  alternatives are scored/ranked by arrival, duration,
  transfers, walking, and delay risk with transparent weights,
  and the best reroute is compared against the earliest-arrival
  baseline. Filtering is local over the itineraries MOTIS
  returned; a clean alternative MOTIS did not return is
  invisible here, and all-disrupted/empty is named honestly,
  never invented service.
- ``transit_reroute_watch`` — one poll of ``transit_reroute``
  compared against a caller-supplied previous receipt/snapshot:
  named change events (best_changed, arrival_slipped,
  watched_cancelled, new_alert, recovered, no_change,
  rung_down), a hash receipt binding spec + previous + current,
  caller-owned watch state (no persistence claimed, delivery is
  receipt-only, no external send).
- ``transit_reroute_watch_delivery`` — delivery seam for
  watch events: a hash-verified watch receipt encoded per
  allowlisted channel (telegram/whatsapp/http/file plain-word
  renderers), handed only under strict boolean authorization
  to a caller-injected sender (no built-in sender, no external
  send claimed), dedupe by event+receipt hash, ack/nack
  receipts hash-chained, bounded retry plan via injected
  clock, quiet/no_change suppression receipted, proof levels
  encoded != handed_off != received != acked.
- ``transit_reroute_watch_delivery_audit`` — read-only audit
  over caller-owned delivery results/receipts (optional
  prior_delivery anchor + watch receipt cross-binding):
  delivery/channel/dedupe hash-chain recomputation,
  ack/nack/partial/retry/dead-letter completeness,
  dedupe/cooldown violations, fixture-as-live critical,
  secret-echo refusal, closed finding vocabulary, hash
  receipt + verify, escaped digest; no sender called, no
  socket, delivery receipt-only.
- ``transit_reroute_watch_delivery_audit_watch`` — one audit
  poll vs caller-owned previous audit-watch/audit receipt
  (hash-verified strict) under hashed spec thresholds:
  baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/
  recovered/rung_down named, current audit supplied or
  derived by re-running the audit, verify re-derives,
  receipt-only, no external send.
- ``transit_reroute_watch_delivery_audit_watch_delivery``
  — delivery seam for audit-watch events: a hash-verified
  audit-watch receipt encoded per allowlisted channel
  (telegram/whatsapp/http/file), handed only under strict
  boolean authorization to a caller-injected sender (no
  built-in sender; endpoint encode-only named, GET pure
  read), dedupe/cooldown via caller-owned prior_delivery,
  ack/nack hash-chained receipts, bounded retry via
  injected clock, partial/dead-letter named, fixture
  sender labelled never live, proof encoded != handed_off
  != received != acked.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit``
  — read-only audit over caller-owned audit-watch delivery
  results/receipts (optional prior_delivery anchor +
  audit-watch receipt cross-binding): delivery/channel/dedupe
  hash recomputation, ack/nack/partial/retry/dead-letter
  completeness, dedupe/cooldown violations, fixture-as-live
  critical, secret-echo refusal, closed finding vocabulary,
  hash receipt + verify, escaped digest; no sender called,
  no socket, MEM_READ, endpoint GET pure-read.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch``
  — one audit poll vs caller-owned previous watch/audit
  receipt (hash-verified strict) under hashed spec
  thresholds: baseline/no_change/new_finding/
  finding_resolved/dead_letter_growth/ack_rate_drop/
  fixture_as_live/recovered/rung_down named, current audit
  supplied or derived by re-running the audit, verify
  re-derives, receipt-only, MEM_READ, no external send.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  — delivery seam for audit-watch delivery audit-watch
  events: a hash-verified PR #172 watch receipt encoded per
  allowlisted channel (telegram/whatsapp/http/file), handed
  only under strict boolean authorization to a caller-injected
  sender (no built-in sender; endpoint encode-only named, GET
  pure read), dedupe/cooldown via caller-owned prior_delivery,
  ack/nack hash-chained receipts, bounded retry via injected
  clock, partial/dead-letter named, fixture sender labelled
  never live, ack never means fixed, proof encoded !=
  handed_off != received != acked.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit``
  — read-only audit over caller-owned audit-watch delivery
  audit-watch delivery results/receipts (optional
  prior_delivery anchor + audit-watch receipt cross-binding):
  delivery/channel/dedupe hash recomputation,
  ack/nack/partial/retry/dead-letter completeness,
  dedupe/cooldown violations, fixture-as-live and
  ack-as-fixed critical, secret-echo refusal, closed finding
  vocabulary, hash receipt + verify, escaped digest; no
  sender called, no socket, MEM_READ, endpoint GET pure-read.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch``
  — audit watch over the PR #189 delivery audit: sealed
  hashed thresholds, caller-owned previous watch/audit
  receipt hash-verified strict, nine closed events
  (baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/
  recovered/rung_down), current audit supplied or derived
  by re-running the audit, ack-claimed-fixed named never
  laundered, verify re-derives, receipt-only, MEM_READ,
  endpoint GET pure-read, no sender/scheduler/persistence.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit``
  — read-only audit over caller-owned audit-watch delivery
  audit-watch delivery audit-watch delivery results/receipts
  (optional prior_delivery anchor + audit-watch receipt
  cross-binding): delivery/channel/dedupe hash
  recomputation, ack/nack/partial/retry/dead-letter
  completeness, dedupe/cooldown violations, fixture-as-live
  and ack-as-fixed critical, secret-echo refusal, closed
  finding vocabulary, hash receipt + verify, escaped digest;
  no sender called, no socket, MEM_READ, endpoint GET
  pure-read.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch``
  — audit watch over the PR #231 delivery audit: sealed
  hashed thresholds, caller-owned previous watch/audit
  receipt hash-verified strict, nine closed events
  (baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/
  recovered/rung_down), current audit supplied or derived
  by re-running the audit, ack-claimed-fixed named never
  laundered, verify re-derives, receipt-only, MEM_READ,
  endpoint GET pure-read, no sender/scheduler/persistence.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  — delivery seam for PR #241 audit-watch events: a
  hash-verified watch receipt encoded per allowlisted
  channel (telegram/whatsapp/http/file), handed only
  under strict boolean authorization to a caller-injected
  sender (no built-in sender; endpoint encode-only named,
  delivery POST-only / verify GET pure-read),
  dedupe/cooldown via caller-owned prior_delivery,
  ack/nack hash-chained receipts, bounded retry via
  injected clock, partial/dead-letter named, fixture
  sender labelled never live, ack never means fixed,
  proof encoded != handed_off != received != acked.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit``
  — read-only delivery audit + verify over PR #257
  delivery receipts: delivery/channel/dedupe hash
  recomputation, ack/nack/partial/retry/dead-letter
  completeness, dedupe/cooldown, fixture-as-live and
  ack-as-fixed critical, closed findings, hash receipt
  + verify, no sender called, no socket, MEM_READ,
  endpoint GET pure-read.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch``
  — audit watch over PR #271 delivery-audit receipts:
  sealed hashed thresholds, caller-owned previous
  receipt hash-verified strict, nine closed events
  (baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/
  recovered/rung_down), current audit supplied or
  derived, below-threshold verdict/chain/receipt-count
  movement named, verify re-derives, receipt-only,
  MEM_READ, endpoint GET pure-read, no sender.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery``
  — delivery seam for PR #287 audit-watch events: a
  hash-verified watch receipt encoded per allowlisted
  channel (telegram/whatsapp/http/file), handed only
  under strict boolean authorization to a caller-injected
  sender (no built-in sender; endpoint encode-only named
  sender_not_injected/rung_down, delivery POST-only /
  verify GET pure-read), dedupe/cooldown via caller-owned
  prior_delivery, ack/nack hash-chained receipts, bounded
  retry via injected clock, partial/dead-letter named,
  fixture sender labelled never live, ack never means
  fixed, proof encoded != handed_off != received !=
  acked, below-threshold movement carried by name.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit``
  — read-only delivery audit + verify over PR #303
  delivery receipts: delivery/channel/dedupe hash
  recomputation, ack/nack/partial/retry/dead-letter
  completeness, dedupe/cooldown, sender-not-injected/
  rung-down/below-threshold-movement naming audited,
  fixture-as-live and ack-as-fixed critical, closed
  findings, hash receipt + verify, no sender called,
  no socket, MEM_READ, endpoint GET pure-read.
- ``transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch``
  — audit watch over PR #320 delivery-audit receipts:
  sealed hashed thresholds, caller-owned previous
  receipt hash-verified strict, nine closed events
  (baseline/no_change/new_finding/finding_resolved/
  dead_letter_growth/ack_rate_drop/fixture_as_live/
  recovered/rung_down), current audit supplied or
  derived, below-threshold verdict/chain/receipt-count
  movement named, movement/rung-down/sender-not-
  injected counts carried, verify re-derives,
  receipt-only, MEM_READ, endpoint GET pure-read,
  delivery POST-only preserved, no sender.
- ``isochrone`` — reachability contours by deterministic local
  computation over one OSRM table request: sampled grid durations,
  per-contour reachable cells, cell-count area estimate, compass
  sector extents, convex hull of reachable cell centres. Honestly
  labelled not-a-network-polygon (Valhalla demo timed out live).
- ``reachable`` — places of a category actually reachable within
  N minutes by car/foot/bike (Overpass candidates + OSRM table
  durations), beyond/unreachable counts named.
- ``element`` — local periodic table: all 118 elements by symbol,
  name, or atomic number, with standard atomic weight, group,
  period, category, electron configuration (Aufbau, exceptions
  named).
- ``compound`` — PubChem PUG REST by name, CID, or SMILES:
  formula, molecular weight, IUPAC name, SMILES, XLogP, H-bond
  counts, synonyms (capped).
- ``formula`` — PubChem fastformula search: compounds matching a
  molecular formula, capped.
- ``molar_mass`` — local formula parser (nested parentheses,
  hydrates with ``.``/``·``) over the periodic table: exact
  composition, mass fractions, total g/mol. Unknown symbols and
  malformed formulas refused named.
- ``constants`` — CODATA/SI physical constants; SI-defining exact
  values flagged exact, measured values carry uncertainty.
- ``convert`` — local unit conversion: length, mass, temperature,
  pressure, energy, speed, area, volume, time. Cross-dimension
  refused named.
- ``brief`` — composition: geocode a place, nearest road, nearby
  places, and (with a destination) a route; failed rungs named.
- ``ask`` — plain words: "route from Lagos to Ibadan",
  "pharmacies near 6.52, 3.38", "where is Lekki Phase 1",
  "element iron", "compound caffeine", "molar mass of H2SO4",
  "constant speed of light", "convert 5 miles to km".

Caps refuse named, never clamp. Network rungs are allowlist-host
only, size-capped, timed out, and injectable for tests. Nominatim
and Overpass are community services: one request per action, no
bulk, attribution carried in every row.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

__all__ = ["route_place_chem", "parse_ask", "register", "ACTIONS",
           "parse_formula", "molar_mass_of", "ELEMENTS", "CONSTANTS"]

ACTIONS = ("status", "sources", "geocode", "reverse", "places",
           "route", "matrix", "nearest", "transit_route",
           "transit_stops", "transit_departures",
           "transit_alerts", "transit_vehicles", "transit_trip",
           "transit_reroute", "transit_reroute_watch",
           "transit_reroute_watch_delivery",
           "transit_reroute_watch_delivery_audit",
           "transit_reroute_watch_delivery_audit_watch",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit",
           "transit_reroute_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch_delivery_audit_watch_"
           "delivery_audit_watch",
           "isochrone",
           "reachable", "element", "compound",
           "formula", "molar_mass", "constants", "convert",
           "brief", "ask")
MAX_LIMIT = 25
MAX_QUERY = 200
MAX_POINTS = 8
MAX_RADIUS_M = 20000
ALLOWED_HOSTS = frozenset({
    "nominatim.openstreetmap.org",
    "overpass-api.de",
    "router.project-osrm.org",
    "routing.openstreetmap.de",
    "pubchem.ncbi.nlm.nih.gov",
    "api.transitous.org",
})
_SOURCES = {
    "geocode": "Nominatim / OpenStreetMap (ODbL, keyless)",
    "reverse": "Nominatim / OpenStreetMap (ODbL, keyless)",
    "places": "Overpass API / OpenStreetMap (ODbL, keyless)",
    "route": "OSRM routing (FOSSGIS demo servers, OSM data)",
    "matrix": "OSRM table (FOSSGIS demo servers, OSM data)",
    "nearest": "OSRM nearest (FOSSGIS demo servers, OSM data)",
    "transit_route": "Transitous MOTIS plan (GTFS feeds, keyless)",
    "transit_stops": "Transitous MOTIS map stops (GTFS, keyless)",
    "transit_departures": "Transitous MOTIS stoptimes (GTFS)",
    "transit_alerts": "Transitous MOTIS v6 stoptimes alert "
                      "attachments (GTFS-RT/SIRI, keyless)",
    "transit_vehicles": "Transitous MOTIS map trips segments "
                        "(GTFS, keyless)",
    "transit_trip": "Transitous MOTIS v6 trip (GTFS, keyless)",
    "transit_reroute_watch_delivery_audit_watch_delivery":
                       "local encoding of hash-verified "
                       "audit-watch events per allowlisted "
                       "channel; handoff only to a caller-"
                       "injected sender under strict "
                       "authorization (no built-in sender, "
                       "endpoint encode-only named, no "
                       "external send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit": "local read-only hash-chain audit over "
             "caller-owned audit-watch delivery receipts "
             "(no sender called, no socket, receipt-only, "
             "no external send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch": "local audit-poll comparison over "
             "caller-owned previous audit state under "
             "hashed thresholds (no sender, no socket, "
             "receipt-only, MEM_READ, no external send "
             "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery":
                       "local encoding of hash-verified "
                       "audit-watch delivery audit-watch "
                       "events per allowlisted channel; "
                       "handoff only to a caller-injected "
                       "sender under strict authorization "
                       "(no built-in sender, endpoint "
                       "encode-only named, no external "
                       "send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit":
                       "local read-only hash-chain audit "
                       "over caller-owned audit-watch "
                       "delivery audit-watch delivery "
                       "receipts (no sender called, no "
                       "socket, receipt-only, MEM_READ, "
                       "no external send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch":
                       "local audit-poll comparison over "
                       "caller-owned previous audit state "
                       "under hashed thresholds (no sender, "
                       "no socket, receipt-only, MEM_READ, "
                       "no external send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery":
                       "local encoding of hash-verified "
                       "audit-watch delivery audit-watch "
                       "delivery audit-watch events per "
                       "allowlisted channel; handoff only "
                       "to a caller-injected sender under "
                       "strict authorization (no built-in "
                       "sender, endpoint encode-only "
                       "named, GET pure-read, no external "
                       "send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch":
                       "local audit-poll comparison over "
                       "caller-owned previous audit state "
                       "under hashed thresholds (no sender, "
                       "no socket, receipt-only, MEM_READ, "
                       "GET pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit":
                       "local read-only hash-chain audit "
                       "over caller-owned audit-watch "
                       "delivery audit-watch delivery "
                       "audit-watch delivery receipts "
                       "(no sender called, no socket, "
                       "receipt-only, MEM_READ, GET "
                       "pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery":
                       "local encoding of hash-verified "
                       "PR #241 audit-watch events per "
                       "allowlisted channel; handoff only "
                       "to a caller-injected sender under "
                       "strict authorization (no built-in "
                       "sender, endpoint encode-only "
                       "named, delivery POST-only / verify "
                       "GET pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit":
                       "local read-only hash-chain audit "
                       "over caller-owned PR #257 "
                       "audit-watch delivery receipts "
                       "(no sender called, no socket, "
                       "receipt-only, MEM_READ, GET "
                       "pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch":
                       "local audit-poll comparison over "
                       "caller-owned previous PR #271 "
                       "audit-watch/audit receipt "
                       "hash-verified strict under hashed "
                       "thresholds (no sender, no socket, "
                       "receipt-only, MEM_READ, GET "
                       "pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery":
                       "local encoding of hash-verified "
                       "PR #287 audit-watch events per "
                       "allowlisted channel; handoff only "
                       "to a caller-injected sender under "
                       "strict authorization (no built-in "
                       "sender, endpoint encode-only "
                       "named sender_not_injected/"
                       "rung_down, delivery POST-only / "
                       "verify GET pure-read, no external "
                       "send claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit":
                       "local read-only hash-chain audit "
                       "over caller-owned PR #303 "
                       "audit-watch delivery receipts "
                       "(no sender called, no socket, "
                       "receipt-only, MEM_READ, GET "
                       "pure-read, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch":
                       "local audit-poll comparison over "
                       "caller-owned previous PR #320 "
                       "audit-watch/audit receipt "
                       "hash-verified strict under hashed "
                       "thresholds (no sender, no socket, "
                       "receipt-only, MEM_READ, GET "
                       "pure-read, no external send "
                       "claimed)",
    "transit_reroute": "local disruption scoring over "
                       "Transitous MOTIS plan pool (GTFS + "
                       "GTFS-RT alerts, keyless)",
    "transit_reroute_watch_delivery": "local encoding of "
                       "hash-verified watch events per "
                       "allowlisted channel; handoff only "
                       "to a caller-injected sender under "
                       "strict authorization (no built-in "
                       "sender, no external send claimed)",
    "transit_reroute_watch_delivery_audit": "local "
                       "read-only hash-chain audit over "
                       "caller-owned delivery receipts "
                       "(no sender called, no socket, "
                       "receipt-only, no external send "
                       "claimed)",
    "transit_reroute_watch_delivery_audit_watch":
                       "local audit-poll comparison over "
                       "caller-owned previous audit state "
                       "under hashed thresholds (no "
                       "sender, no socket, receipt-only, "
                       "no external send claimed)",
    "transit_reroute_watch": "local change comparison over "
                       "transit_reroute polls vs caller-owned "
                       "previous receipt/snapshot (Transitous "
                       "MOTIS pool, keyless; receipt-only "
                       "delivery, no external send)",
    "isochrone": "local sampled-grid hull over OSRM table",
    "reachable": "local composition over Overpass + OSRM table",
    "element": "local periodic table (standard atomic weights)",
    "compound": "PubChem PUG REST (keyless)",
    "formula": "PubChem PUG REST fastformula (keyless)",
    "molar_mass": "local formula parser over periodic table",
    "constants": "local CODATA/SI constants table",
    "convert": "local unit conversion (SI definitions)",
    "brief": "local composition over geocode/nearest/places/route",
}
_PROFILES = {"car": "routed-car", "driving": "routed-car",
             "foot": "routed-foot", "walking": "routed-foot",
             "bike": "routed-bike", "cycling": "routed-bike"}
# Closed places vocabulary -> OSM tag filter. Anything outside is
# refused named with the vocabulary, never passed raw to Overpass.
_PLACE_CATEGORIES = {
    "cafe": '["amenity"="cafe"]',
    "restaurant": '["amenity"="restaurant"]',
    "fast_food": '["amenity"="fast_food"]',
    "bar": '["amenity"="bar"]',
    "pharmacy": '["amenity"="pharmacy"]',
    "hospital": '["amenity"="hospital"]',
    "clinic": '["amenity"="clinic"]',
    "fuel": '["amenity"="fuel"]',
    "atm": '["amenity"="atm"]',
    "bank": '["amenity"="bank"]',
    "school": '["amenity"="school"]',
    "university": '["amenity"="university"]',
    "police": '["amenity"="police"]',
    "fire_station": '["amenity"="fire_station"]',
    "parking": '["amenity"="parking"]',
    "bus_station": '["amenity"="bus_station"]',
    "marketplace": '["amenity"="marketplace"]',
    "place_of_worship": '["amenity"="place_of_worship"]',
    "hotel": '["tourism"="hotel"]',
    "museum": '["tourism"="museum"]',
    "park": '["leisure"="park"]',
    "supermarket": '["shop"="supermarket"]',
    "bakery": '["shop"="bakery"]',
    "charging_station": '["amenity"="charging_station"]',
}


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _rung(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "rung_failed", "error": msg}


def _num(name: str, value: Any, lo: float, hi: float) -> float | dict:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _bad(f"{name} must be a number, got {value!r}")
    value = float(value)
    if not math.isfinite(value) or not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _int(name: str, value: Any, lo: int, hi: int) -> int | dict:
    if isinstance(value, bool) or not isinstance(value, int):
        return _bad(f"{name} must be an integer, got {value!r}")
    if not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _point(lat: Any, lon: Any) -> tuple | dict:
    if lat is None or lon is None:
        return _bad("latitude and longitude are required together")
    la = _num("latitude", lat, -90.0, 90.0)
    if isinstance(la, dict):
        return la
    lo = _num("longitude", lon, -180.0, 180.0)
    if isinstance(lo, dict):
        return lo
    return (la, lo)


def _query_text(name: str, value: Any) -> str | dict:
    if not isinstance(value, str) or not value.strip():
        return _bad(f"{name} must be a non-empty string")
    if len(value.strip()) > MAX_QUERY:
        return _bad(f"{name} must be <= {MAX_QUERY} chars")
    return value.strip()


def _fetch_json(url: str, timeout_s: int = 25,
                post_data: bytes | None = None) -> Any:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"host {host!r} is not an atlas-lab rung")
    # One retry on a transient connection failure (demo rungs
    # close connections under load; live-observed 2026-12-25).
    # HTTP status answers are never retried: they are answers.
    raw = b""
    for attempt in (1, 2):
        req = urllib.request.Request(
            url, data=post_data,
            headers={"User-Agent": "nomorals-route-place-chem/1"})
        try:
            with urllib.request.urlopen(
                    req, timeout=timeout_s) as resp:
                final_host = urllib.parse.urlparse(
                    resp.geturl()).hostname or ""
                if final_host not in ALLOWED_HOSTS:
                    raise ValueError(
                        f"redirect to non-rung host "
                        f"{final_host!r}")
                raw = resp.read(1_000_001)
            break
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, ConnectionError,
                TimeoutError):
            if attempt == 2:
                raise
            time.sleep(0.5)
    if len(raw) > 1_000_000:
        raise ValueError("rung response exceeded 1MB cap")
    return json.loads(raw.decode("utf-8"))


def _prov(action: str, now: float, **extra: Any) -> dict[str, Any]:
    return {"organ": "route_place_chem", "action": action,
            "source": _SOURCES[action], "retrieved_at": now, **extra}


def _haversine_m(a: tuple, b: tuple) -> float:
    r = 6371008.8
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = math.radians(b[0] - a[0])
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) \
        * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ── periodic table ───────────────────────────────────────────────
# symbol name atomic_weight category group period; weight in
# brackets in the source data = mass number of longest-lived
# isotope for elements with no standard atomic weight.
_ELEMENT_ROWS = """
H hydrogen 1.008 nonmetal 1 1
He helium 4.0026 noble_gas 18 1
Li lithium 6.94 alkali_metal 1 2
Be beryllium 9.0122 alkaline_earth 2 2
B boron 10.81 metalloid 13 2
C carbon 12.011 nonmetal 14 2
N nitrogen 14.007 nonmetal 15 2
O oxygen 15.999 nonmetal 16 2
F fluorine 18.998 halogen 17 2
Ne neon 20.180 noble_gas 18 2
Na sodium 22.990 alkali_metal 1 3
Mg magnesium 24.305 alkaline_earth 2 3
Al aluminium 26.982 post_transition 13 3
Si silicon 28.085 metalloid 14 3
P phosphorus 30.974 nonmetal 15 3
S sulfur 32.06 nonmetal 16 3
Cl chlorine 35.45 halogen 17 3
Ar argon 39.948 noble_gas 18 3
K potassium 39.098 alkali_metal 1 4
Ca calcium 40.078 alkaline_earth 2 4
Sc scandium 44.956 transition_metal 3 4
Ti titanium 47.867 transition_metal 4 4
V vanadium 50.942 transition_metal 5 4
Cr chromium 51.996 transition_metal 6 4
Mn manganese 54.938 transition_metal 7 4
Fe iron 55.845 transition_metal 8 4
Co cobalt 58.933 transition_metal 9 4
Ni nickel 58.693 transition_metal 10 4
Cu copper 63.546 transition_metal 11 4
Zn zinc 65.38 transition_metal 12 4
Ga gallium 69.723 post_transition 13 4
Ge germanium 72.630 metalloid 14 4
As arsenic 74.922 metalloid 15 4
Se selenium 78.971 nonmetal 16 4
Br bromine 79.904 halogen 17 4
Kr krypton 83.798 noble_gas 18 4
Rb rubidium 85.468 alkali_metal 1 5
Sr strontium 87.62 alkaline_earth 2 5
Y yttrium 88.906 transition_metal 3 5
Zr zirconium 91.224 transition_metal 4 5
Nb niobium 92.906 transition_metal 5 5
Mo molybdenum 95.95 transition_metal 6 5
Tc technetium 98 transition_metal 7 5
Ru ruthenium 101.07 transition_metal 8 5
Rh rhodium 102.91 transition_metal 9 5
Pd palladium 106.42 transition_metal 10 5
Ag silver 107.87 transition_metal 11 5
Cd cadmium 112.41 transition_metal 12 5
In indium 114.82 post_transition 13 5
Sn tin 118.71 post_transition 14 5
Sb antimony 121.76 metalloid 15 5
Te tellurium 127.60 metalloid 16 5
I iodine 126.90 halogen 17 5
Xe xenon 131.29 noble_gas 18 5
Cs caesium 132.91 alkali_metal 1 6
Ba barium 137.33 alkaline_earth 2 6
La lanthanum 138.91 lanthanide 3 6
Ce cerium 140.12 lanthanide 3 6
Pr praseodymium 140.91 lanthanide 3 6
Nd neodymium 144.24 lanthanide 3 6
Pm promethium 145 lanthanide 3 6
Sm samarium 150.36 lanthanide 3 6
Eu europium 151.96 lanthanide 3 6
Gd gadolinium 157.25 lanthanide 3 6
Tb terbium 158.93 lanthanide 3 6
Dy dysprosium 162.50 lanthanide 3 6
Ho holmium 164.93 lanthanide 3 6
Er erbium 167.26 lanthanide 3 6
Tm thulium 168.93 lanthanide 3 6
Yb ytterbium 173.05 lanthanide 3 6
Lu lutetium 174.97 lanthanide 3 6
Hf hafnium 178.49 transition_metal 4 6
Ta tantalum 180.95 transition_metal 5 6
W tungsten 183.84 transition_metal 6 6
Re rhenium 186.21 transition_metal 7 6
Os osmium 190.23 transition_metal 8 6
Ir iridium 192.22 transition_metal 9 6
Pt platinum 195.08 transition_metal 10 6
Au gold 196.97 transition_metal 11 6
Hg mercury 200.59 transition_metal 12 6
Tl thallium 204.38 post_transition 13 6
Pb lead 207.2 post_transition 14 6
Bi bismuth 208.98 post_transition 15 6
Po polonium 209 post_transition 16 6
At astatine 210 halogen 17 6
Rn radon 222 noble_gas 18 6
Fr francium 223 alkali_metal 1 7
Ra radium 226 alkaline_earth 2 7
Ac actinium 227 actinide 3 7
Th thorium 232.04 actinide 3 7
Pa protactinium 231.04 actinide 3 7
U uranium 238.03 actinide 3 7
Np neptunium 237 actinide 3 7
Pu plutonium 244 actinide 3 7
Am americium 243 actinide 3 7
Cm curium 247 actinide 3 7
Bk berkelium 247 actinide 3 7
Cf californium 251 actinide 3 7
Es einsteinium 252 actinide 3 7
Fm fermium 257 actinide 3 7
Md mendelevium 258 actinide 3 7
No nobelium 259 actinide 3 7
Lr lawrencium 266 actinide 3 7
Rf rutherfordium 267 transition_metal 4 7
Db dubnium 268 transition_metal 5 7
Sg seaborgium 269 transition_metal 6 7
Bh bohrium 270 transition_metal 7 7
Hs hassium 277 transition_metal 8 7
Mt meitnerium 278 unknown 9 7
Ds darmstadtium 281 unknown 10 7
Rg roentgenium 282 unknown 11 7
Cn copernicium 285 unknown 12 7
Nh nihonium 286 unknown 13 7
Fl flerovium 289 unknown 14 7
Mc moscovium 290 unknown 15 7
Lv livermorium 293 unknown 16 7
Ts tennessine 294 unknown 17 7
Og oganesson 294 unknown 18 7
"""
ELEMENTS: dict[str, dict[str, Any]] = {}
for _z, _line in enumerate(_ELEMENT_ROWS.strip().splitlines(), 1):
    _sym, _name, _w, _cat, _g, _p = _line.split()
    ELEMENTS[_sym] = {
        "atomic_number": _z, "symbol": _sym, "name": _name,
        "atomic_weight": float(_w), "category": _cat,
        "group": int(_g), "period": int(_p)}
_ELEMENT_BY_NAME = {e["name"]: e for e in ELEMENTS.values()}
_ELEMENT_BY_NAME.update({"aluminum": ELEMENTS["Al"],
                         "cesium": ELEMENTS["Cs"],
                         "sulphur": ELEMENTS["S"]})
# Aufbau exceptions where the simple filling order is wrong.
_CONFIG_EXCEPTIONS = {"Cr", "Cu", "Nb", "Mo", "Ru", "Rh", "Pd",
                      "Ag", "Pt", "Au", "La", "Ce", "Gd", "Ac",
                      "Th", "Pa", "U", "Np", "Cm", "Lr"}
_ORBITALS = [(1, "s", 2), (2, "s", 2), (2, "p", 6), (3, "s", 2),
             (3, "p", 6), (4, "s", 2), (3, "d", 10), (4, "p", 6),
             (5, "s", 2), (4, "d", 10), (5, "p", 6), (6, "s", 2),
             (4, "f", 14), (5, "d", 10), (6, "p", 6), (7, "s", 2),
             (5, "f", 14), (6, "d", 10), (7, "p", 6)]


def _electron_config(z: int) -> str:
    parts, left = [], z
    for n, sub, cap in _ORBITALS:
        if left <= 0:
            break
        take = min(cap, left)
        parts.append(f"{n}{sub}{take}")
        left -= take
    return " ".join(parts)


def parse_formula(formula: str) -> dict[str, int] | dict:
    """Parse a molecular formula into element counts.

    Supports nested parentheses/brackets and hydrate segments
    separated by '.' or '·' with a leading coefficient, e.g.
    Ca(OH)2, CuSO4·5H2O. Unknown symbols and malformed input are
    refused named, never guessed."""
    if not isinstance(formula, str) or not formula.strip():
        return _bad("formula must be a non-empty string")
    text = formula.strip().replace("·", ".").replace(" ", "")
    if len(text) > 200:
        return _bad("formula must be <= 200 chars")
    total: dict[str, int] = {}
    for segment in text.split("."):
        if not segment:
            return _bad(f"empty hydrate segment in {formula!r}")
        coeff = 1
        m = re.match(r"^(\d+)", segment)
        if m and len(segment) > len(m.group(1)):
            coeff = int(m.group(1))
            segment = segment[len(m.group(1)):]
            if coeff <= 0 or coeff > 1000:
                return _bad("hydrate coefficient must be 1..1000")
        stack: list[dict[str, int]] = [{}]
        i = 0
        while i < len(segment):
            ch = segment[i]
            if ch in "([{":
                stack.append({})
                i += 1
            elif ch in ")]}":
                if len(stack) < 2:
                    return _bad(f"unbalanced {ch!r} in {formula!r}")
                group = stack.pop()
                if not group:
                    return _bad(f"empty group in {formula!r}")
                i += 1
                m = re.match(r"\d+", segment[i:])
                mult = int(m.group(0)) if m else 1
                if m:
                    i += len(m.group(0))
                if mult <= 0 or mult > 10000:
                    return _bad("group multiplier must be 1..10000")
                for sym, n in group.items():
                    stack[-1][sym] = stack[-1].get(sym, 0) + n * mult
            elif ch.isupper():
                sym = ch
                if i + 1 < len(segment) and segment[i + 1].islower():
                    sym += segment[i + 1]
                    i += 1
                if sym not in ELEMENTS:
                    return _bad(f"unknown element symbol {sym!r}")
                i += 1
                m = re.match(r"\d+", segment[i:])
                n = int(m.group(0)) if m else 1
                if m:
                    i += len(m.group(0))
                if n <= 0 or n > 10000:
                    return _bad("atom count must be 1..10000")
                stack[-1][sym] = stack[-1].get(sym, 0) + n
            else:
                return _bad(f"unexpected character {ch!r} in "
                            f"formula {formula!r}")
        if len(stack) != 1:
            return _bad(f"unbalanced brackets in {formula!r}")
        for sym, n in stack[0].items():
            total[sym] = total.get(sym, 0) + n * coeff
    if not total:
        return _bad(f"no elements parsed from {formula!r}")
    return total


def molar_mass_of(formula: str) -> dict[str, Any]:
    comp = parse_formula(formula)
    if "ok" in comp:
        return comp
    rows, total = [], 0.0
    for sym in sorted(comp, key=lambda s: ELEMENTS[s]["atomic_number"]):
        e = ELEMENTS[sym]
        mass = e["atomic_weight"] * comp[sym]
        total += mass
        rows.append({"symbol": sym, "name": e["name"],
                     "count": comp[sym],
                     "atomic_weight": e["atomic_weight"],
                     "mass_contribution": round(mass, 6)})
    for row in rows:
        row["mass_fraction"] = round(
            row["mass_contribution"] / total, 6) if total else None
    return {"composition": rows, "molar_mass_g_per_mol": round(total, 6),
            "total_atoms": sum(comp.values())}


# ── physical constants (CODATA 2022 / SI) ────────────────────────
CONSTANTS: dict[str, dict[str, Any]] = {
    "speed_of_light": {"value": 299792458, "unit": "m/s",
                       "exact": True, "symbol": "c"},
    "planck": {"value": 6.62607015e-34, "unit": "J/Hz",
               "exact": True, "symbol": "h"},
    "elementary_charge": {"value": 1.602176634e-19, "unit": "C",
                          "exact": True, "symbol": "e"},
    "boltzmann": {"value": 1.380649e-23, "unit": "J/K",
                  "exact": True, "symbol": "kB"},
    "avogadro": {"value": 6.02214076e23, "unit": "1/mol",
                 "exact": True, "symbol": "NA"},
    "gas_constant": {"value": 8.31446261815324, "unit": "J/(mol K)",
                     "exact": True, "symbol": "R",
                     "note": "NA*kB, exact by SI definitions"},
    "gravitational": {"value": 6.67430e-11,
                      "unit": "m^3/(kg s^2)", "exact": False,
                      "uncertainty": 0.00015e-11, "symbol": "G"},
    "electron_mass": {"value": 9.109383713e-31, "unit": "kg",
                      "exact": False, "uncertainty": 0.000000028e-31,
                      "symbol": "me"},
    "proton_mass": {"value": 1.67262192595e-27, "unit": "kg",
                    "exact": False,
                    "uncertainty": 0.00000000052e-27, "symbol": "mp"},
    "fine_structure": {"value": 7.2973525643e-3, "unit": "1",
                       "exact": False, "uncertainty": 0.0000000011e-3,
                       "symbol": "alpha"},
    "standard_gravity": {"value": 9.80665, "unit": "m/s^2",
                         "exact": True, "symbol": "g0",
                         "note": "conventional exact value"},
    "astronomical_unit": {"value": 149597870700, "unit": "m",
                          "exact": True, "symbol": "au"},
    "electron_volt": {"value": 1.602176634e-19, "unit": "J",
                      "exact": True, "symbol": "eV"},
    "faraday": {"value": 96485.3321233100184, "unit": "C/mol",
                "exact": True, "symbol": "F",
                "note": "NA*e, exact by SI definitions"},
}
_CONSTANT_ALIASES = {"c": "speed_of_light", "h": "planck",
                     "kb": "boltzmann", "na": "avogadro",
                     "g": "gravitational", "r": "gas_constant",
                     "alpha": "fine_structure", "au": "astronomical_unit"}

# ── unit conversion ──────────────────────────────────────────────
# dimension -> unit -> factor to SI base (temperature special-cased)
_UNITS: dict[str, dict[str, float]] = {
    "length": {"m": 1, "km": 1000, "cm": 0.01, "mm": 0.001,
               "mile": 1609.344, "yard": 0.9144, "foot": 0.3048,
               "inch": 0.0254, "nautical_mile": 1852,
               "light_year": 9460730472580800},
    "mass": {"kg": 1, "g": 0.001, "mg": 1e-6, "tonne": 1000,
             "pound": 0.45359237, "ounce": 0.028349523125},
    "pressure": {"pa": 1, "kpa": 1000, "bar": 100000,
                 "atm": 101325, "psi": 6894.757293168,
                 "mmhg": 133.322387415},
    "energy": {"j": 1, "kj": 1000, "cal": 4.184, "kcal": 4184,
               "kwh": 3600000, "ev": 1.602176634e-19,
               "btu": 1055.05585262},
    "speed": {"m/s": 1, "km/h": 1000 / 3600, "mph": 0.44704,
              "knot": 1852 / 3600},
    "area": {"m2": 1, "km2": 1e6, "hectare": 10000,
             "acre": 4046.8564224, "ft2": 0.09290304},
    "volume": {"m3": 1, "litre": 0.001, "ml": 1e-6,
               "gallon_us": 0.003785411784, "ft3": 0.028316846592},
    "time": {"s": 1, "min": 60, "hour": 3600, "day": 86400,
             "week": 604800},
}
_UNIT_ALIASES = {"miles": "mile", "mi": "mile", "kmh": "km/h",
                 "kph": "km/h", "lbs": "pound", "lb": "pound",
                 "oz": "ounce", "l": "litre", "liter": "litre",
                 "liters": "litre", "litres": "litre",
                 "feet": "foot", "ft": "foot", "inches": "inch",
                 "in": "inch", "yards": "yard", "yd": "yard",
                 "hours": "hour", "hr": "hour", "mins": "min",
                 "minutes": "min", "seconds": "s", "sec": "s",
                 "days": "day", "weeks": "week", "grams": "g",
                 "kilograms": "kg", "tonnes": "tonne",
                 "knots": "knot", "acres": "acre",
                 "hectares": "hectare", "gallons": "gallon_us",
                 "celsius": "c", "fahrenheit": "f", "kelvin": "k"}


def _convert(value: Any, from_unit: str, to_unit: str) -> dict:
    v = _num("value", value, -1e308, 1e308)
    if isinstance(v, dict):
        return v
    fu = _UNIT_ALIASES.get(from_unit.strip().lower(),
                           from_unit.strip().lower())
    tu = _UNIT_ALIASES.get(to_unit.strip().lower(),
                           to_unit.strip().lower())
    if fu in ("c", "f", "k") or tu in ("c", "f", "k"):
        if fu not in ("c", "f", "k") or tu not in ("c", "f", "k"):
            return _bad(f"cannot convert {from_unit!r} to "
                        f"{to_unit!r}: temperature vs other dimension")
        kelvin = {"c": v + 273.15, "f": (v + 459.67) * 5 / 9,
                  "k": v}[fu]
        if kelvin < 0:
            return _bad("temperature below absolute zero")
        out = {"c": kelvin - 273.15, "f": kelvin * 9 / 5 - 459.67,
               "k": kelvin}[tu]
        return {"value": v, "from_unit": fu, "to_unit": tu,
                "result": out, "dimension": "temperature"}
    fdim = next((d for d, us in _UNITS.items() if fu in us), None)
    tdim = next((d for d, us in _UNITS.items() if tu in us), None)
    if fdim is None:
        return _bad(f"unknown unit {from_unit!r}; known dimensions: "
                    + ", ".join(sorted(_UNITS)) + ", temperature")
    if tdim is None:
        return _bad(f"unknown unit {to_unit!r}")
    if fdim != tdim:
        return _bad(f"cannot convert {fdim} ({fu}) to {tdim} ({tu})")
    result = v * _UNITS[fdim][fu] / _UNITS[fdim][tu]
    return {"value": v, "from_unit": fu, "to_unit": tu,
            "result": result, "dimension": fdim}


# ── network rungs ────────────────────────────────────────────────
def _geocode(query: str, limit: int, fetch: Callable,
             now: float) -> dict:
    qs = urllib.parse.urlencode({
        "q": query, "format": "jsonv2", "limit": limit,
        "addressdetails": 1})
    data = fetch(f"https://nominatim.openstreetmap.org/search?{qs}")
    if not isinstance(data, list):
        raise ValueError("geocode rung returned non-list JSON")
    rows = []
    for item in data[:limit]:
        rows.append({
            "display_name": item.get("display_name"),
            "latitude": float(item["lat"]),
            "longitude": float(item["lon"]),
            "category": item.get("category"),
            "type": item.get("type"),
            "importance": item.get("importance"),
            "osm_type": item.get("osm_type"),
            "osm_id": item.get("osm_id"),
            "bounding_box": item.get("boundingbox"),
            "address": item.get("address") or {},
            "provenance": _prov("geocode", now)})
    return {"ok": True, "action": "geocode", "query": query,
            "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "provenance": _prov("geocode", now)}


def _reverse(lat: float, lon: float, zoom: int, fetch: Callable,
             now: float) -> dict:
    qs = urllib.parse.urlencode({
        "lat": lat, "lon": lon, "format": "jsonv2", "zoom": zoom,
        "addressdetails": 1})
    data = fetch(f"https://nominatim.openstreetmap.org/reverse?{qs}")
    if not isinstance(data, dict) or "display_name" not in data:
        raise ValueError("reverse rung found no address for point")
    return {"ok": True, "action": "reverse",
            "point": {"latitude": lat, "longitude": lon},
            "zoom": zoom, "display_name": data.get("display_name"),
            "category": data.get("category"),
            "type": data.get("type"),
            "osm_type": data.get("osm_type"),
            "osm_id": data.get("osm_id"),
            "address": data.get("address") or {},
            "provenance": _prov("reverse", now)}


def _places(category: str, lat: float, lon: float, radius: int,
            limit: int, fetch: Callable, now: float) -> dict:
    tag = _PLACE_CATEGORIES.get(category)
    if tag is None:
        return _bad(f"unknown places category {category!r}; "
                    f"vocabulary: {', '.join(sorted(_PLACE_CATEGORIES))}")
    ql = (f"[out:json][timeout:25];"
          f"(node{tag}(around:{radius},{lat},{lon});"
          f"way{tag}(around:{radius},{lat},{lon}););"
          f"out center body {limit * 3};")
    data = fetch("https://overpass-api.de/api/interpreter",
                 post_data=urllib.parse.urlencode(
                     {"data": ql}).encode())
    if not isinstance(data, dict):
        raise ValueError("places rung returned non-object JSON")
    rows = []
    for el in data.get("elements") or []:
        center = el.get("center") or el
        ela, elo = center.get("lat"), center.get("lon")
        if ela is None or elo is None:
            continue
        tags = el.get("tags") or {}
        rows.append({
            "name": tags.get("name"),
            "latitude": ela, "longitude": elo,
            "distance_m": round(_haversine_m((lat, lon), (ela, elo)), 1),
            "osm_type": el.get("type"), "osm_id": el.get("id"),
            "tags": {k: tags[k] for k in sorted(tags)[:12]},
            "provenance": _prov("places", now)})
    rows.sort(key=lambda r: r["distance_m"])
    rows = rows[:limit]
    return {"ok": True, "action": "places", "category": category,
            "point": {"latitude": lat, "longitude": lon},
            "radius_m": radius, "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "provenance": _prov("places", now)}


def _osrm_base(profile: str) -> str | dict:
    svc = _PROFILES.get((profile or "car").strip().lower())
    if svc is None:
        return _bad(f"unknown profile {profile!r}; use car|foot|bike")
    return f"https://routing.openstreetmap.de/{svc}"


def _coord_str(points: list[tuple]) -> str:
    return ";".join(f"{lon},{lat}" for lat, lon in points)


def _route(points: list[tuple], profile: str, fetch: Callable,
           now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    url = (f"{base}/route/v1/driving/{_coord_str(points)}"
           f"?overview=false&steps=true&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok" \
            or not data.get("routes"):
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"route rung returned code {code!r} "
                         "(no routable path between points)")
    route = data["routes"][0]
    legs, steps = [], []
    for leg in route.get("legs") or []:
        legs.append({"distance_m": leg.get("distance"),
                     "duration_s": leg.get("duration"),
                     "summary": leg.get("summary")})
        for step in leg.get("steps") or []:
            maneuver = step.get("maneuver") or {}
            steps.append({
                "instruction_type": maneuver.get("type"),
                "modifier": maneuver.get("modifier"),
                "road_name": step.get("name") or None,
                "distance_m": step.get("distance"),
                "duration_s": step.get("duration")})
    waypoints = [{"latitude": (w.get("location") or [None, None])[1],
                  "longitude": (w.get("location") or [None, None])[0],
                  "snapped_name": w.get("name") or None,
                  "snap_distance_m": w.get("distance")}
                 for w in data.get("waypoints") or []]
    return {"ok": True, "action": "route", "profile": profile,
            "points": [{"latitude": la, "longitude": lo}
                       for la, lo in points],
            "distance_m": route.get("distance"),
            "duration_s": route.get("duration"),
            "legs": legs, "steps": steps[:100],
            "steps_truncated_named": len(steps) > 100,
            "waypoints": waypoints,
            "provenance": _prov(
                "route", now,
                note="demo routing server; durations are free-flow "
                     "model estimates, not live traffic")}


def _matrix(origins: list[tuple], destinations: list[tuple],
            profile: str, fetch: Callable, now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    points = origins + destinations
    src = ";".join(str(i) for i in range(len(origins)))
    dst = ";".join(str(len(origins) + i)
                   for i in range(len(destinations)))
    url = (f"{base}/table/v1/driving/{_coord_str(points)}"
           f"?sources={src}&destinations={dst}"
           f"&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok":
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"matrix rung returned code {code!r}")
    durations = data.get("durations") or []
    distances = data.get("distances") or []
    unreachable = sum(1 for row in durations for v in row if v is None)
    return {"ok": True, "action": "matrix", "profile": profile,
            "origins": [{"latitude": la, "longitude": lo}
                        for la, lo in origins],
            "destinations": [{"latitude": la, "longitude": lo}
                             for la, lo in destinations],
            "durations_s": durations, "distances_m": distances,
            "unreachable_pairs_named": unreachable,
            "provenance": _prov("matrix", now)}


def _nearest(lat: float, lon: float, profile: str, fetch: Callable,
             now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    data = fetch(f"{base}/nearest/v1/driving/{lon},{lat}?number=3")
    if not isinstance(data, dict) or data.get("code") != "Ok" \
            or not data.get("waypoints"):
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"nearest rung returned code {code!r}")
    rows = [{"latitude": (w.get("location") or [None, None])[1],
             "longitude": (w.get("location") or [None, None])[0],
             "road_name": w.get("name") or None,
             "distance_m": w.get("distance")}
            for w in data["waypoints"]]
    return {"ok": True, "action": "nearest", "profile": profile,
            "point": {"latitude": lat, "longitude": lon},
            "results": rows, "provenance": _prov("nearest", now)}


# ── transit + isochrone/reachability ─────────────────────────────
# Transitous (MOTIS) is a keyless public-transit rung over GTFS
# feeds. Coverage is feed-dependent: an empty answer in a city
# with no feed is a named empty with a coverage note, never proof
# that no transit exists there. Valhalla's public isochrone demo
# timed out on live probe (2026-12-25), so isochrones are a
# deterministic local computation over one OSRM table request:
# sampled grid durations + convex hull of reachable cell centres,
# labelled as exactly that, never as a network polygon.
_TRANSIT_BASE = "https://api.transitous.org/api/v1"
_TRANSIT_MODES = frozenset({
    "BUS", "TRAM", "SUBWAY", "METRO", "SUBURBAN",
    "REGIONAL_RAIL", "LONG_DISTANCE", "HIGHSPEED_RAIL",
    "NIGHT_RAIL", "COACH", "FERRY", "CABLE_CAR", "GONDOLA",
    "FUNICULAR", "AERIAL_LIFT"})
MAX_ITINERARIES = 10
MAX_CONTOURS = 4
MAX_MINUTES = 120
MAX_GRID = 11


def _parse_modes(modes: str) -> list[str] | dict:
    if not modes or not str(modes).strip():
        return []
    parts = [p.strip().upper().replace(" ", "_")
             for p in str(modes).split(",") if p.strip()]
    bad = [p for p in parts if p not in _TRANSIT_MODES]
    if bad:
        return _bad(f"unknown transit mode(s) {bad}; vocabulary: "
                    + ",".join(sorted(_TRANSIT_MODES)))
    if len(parts) != len(set(parts)):
        return _bad("modes must not repeat")
    return parts


def _parse_depart_at(depart_at: str, now: float) -> str | dict:
    import datetime
    if not depart_at or not str(depart_at).strip():
        return datetime.datetime.fromtimestamp(
            now, datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ")
    text = str(depart_at).strip()
    if len(text) > 40:
        return _bad("depart_at must be <= 40 chars ISO8601")
    try:
        parsed = datetime.datetime.fromisoformat(
            text.replace("Z", "+00:00"))
    except ValueError:
        return _bad(f"depart_at {text!r} is not ISO8601; use "
                    "2026-12-28T10:00:00Z")
    if parsed.tzinfo is None:
        return _bad("depart_at must carry a timezone (Z or "
                    "+HH:MM); a naive local time is ambiguous")
    return parsed.astimezone(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _place_row(place: Any, action: str, now: float) -> dict:
    place = place if isinstance(place, dict) else {}
    return {
        "name": place.get("name"),
        "stop_id": place.get("stopId"),
        "parent_id": place.get("parentId"),
        "latitude": place.get("lat"),
        "longitude": place.get("lon"),
        "timezone": place.get("tz"),
        "track": place.get("track"),
        "scheduled_track": place.get("scheduledTrack"),
        "modes": place.get("modes") or [],
        "vertex_type": place.get("vertexType"),
        "provenance": _prov(action, now)}


def _transit_geocode(query: str, fetch: Callable,
                     prefer_stop: bool = False) -> dict | None:
    qs = urllib.parse.urlencode({"text": query})
    data = fetch(f"{_TRANSIT_BASE}/geocode?{qs}")
    if not isinstance(data, list):
        raise ValueError("transit geocode rung returned non-list")
    rows = [r for r in data if isinstance(r, dict)
            and isinstance(r.get("lat"), (int, float))
            and isinstance(r.get("lon"), (int, float))]
    if not rows:
        return None
    if prefer_stop:
        stop = next((r for r in rows if r.get("type") == "STOP"),
                    None)
        if stop is not None:
            return stop
    return rows[0]


def _transit_route(origin_pt: tuple, dest_pt: tuple,
                   origin_name: str, dest_name: str,
                   depart_at: str, modes: list[str], limit: int,
                   fetch: Callable, now: float) -> dict:
    params = {
        "fromPlace": f"{origin_pt[0]},{origin_pt[1]}",
        "toPlace": f"{dest_pt[0]},{dest_pt[1]}",
        "time": depart_at, "detailedLegs": "false"}
    if modes:
        params["transitModes"] = ",".join(modes)
    qs = urllib.parse.urlencode(params)
    data = fetch(f"{_TRANSIT_BASE}/plan?{qs}")
    if not isinstance(data, dict):
        raise ValueError("transit plan rung returned non-object")
    raw = data.get("itineraries") or []
    itineraries = []
    for itin in raw[:limit]:
        legs = []
        for leg in (itin.get("legs") or [])[:20]:
            stops = leg.get("intermediateStops") or []
            legs.append({
                "mode": leg.get("mode"),
                "trip_id": leg.get("tripId"),
                "route_id": leg.get("routeId"),
                "trip_short_name": leg.get("tripShortName"),
                "route_short_name": leg.get("routeShortName"),
                "route_long_name": leg.get("routeLongName")
                or None,
                "headsign": leg.get("headsign"),
                "agency": leg.get("agencyName"),
                "start_time": leg.get("startTime"),
                "end_time": leg.get("endTime"),
                "scheduled_start_time":
                    leg.get("scheduledStartTime"),
                "scheduled_end_time": leg.get("scheduledEndTime"),
                "duration_s": leg.get("duration"),
                "distance_m": leg.get("distance"),
                "real_time": bool(leg.get("realTime")),
                "cancelled": bool(leg.get("cancelled")),
                "from": _place_row(leg.get("from"),
                                   "transit_route", now),
                "to": _place_row(leg.get("to"),
                                 "transit_route", now),
                "intermediate_stops": [
                    _place_row(s, "transit_route", now)
                    for s in stops[:25]],
                "intermediate_stops_truncated_named":
                    len(stops) > 25,
                "alerts": [
                    _alert_row(a, "transit_route", now,
                               _iso_to_epoch(depart_at))
                    for a in (leg.get("alerts") or [])[:10]],
                "alerts_truncated_named":
                    len(leg.get("alerts") or []) > 10,
                "provenance": _prov("transit_route", now)})
        itineraries.append({
            "duration_s": itin.get("duration"),
            "transfers": itin.get("transfers"),
            "start_time": itin.get("startTime"),
            "end_time": itin.get("endTime"),
            "legs": legs,
            "provenance": _prov("transit_route", now)})
    return {"ok": True, "action": "transit_route",
            "origin": {"name": origin_name or None,
                       "latitude": origin_pt[0],
                       "longitude": origin_pt[1]},
            "destination": {"name": dest_name or None,
                            "latitude": dest_pt[0],
                            "longitude": dest_pt[1]},
            "depart_at": depart_at, "modes": modes,
            "count": len(itineraries),
            "itineraries_returned_by_rung_named": len(raw),
            "itineraries": itineraries,
            "empty_named": len(itineraries) == 0,
            "coverage_note": (
                "Transitous coverage is GTFS-feed dependent; "
                "no itineraries is not proof no transit exists"),
            "provenance": _prov(
                "transit_route", now,
                note="scheduled times unless a leg carries "
                     "real_time=true")}


def _transit_stops(lat: float, lon: float, radius: int,
                   modes: list[str], limit: int,
                   fetch: Callable, now: float) -> dict:
    dlat = radius / 111320.0
    coslat = max(0.01, abs(math.cos(math.radians(lat))))
    dlon = radius / (111320.0 * coslat)
    qs = urllib.parse.urlencode({
        "min": f"{lat - dlat},{lon - dlon}",
        "max": f"{lat + dlat},{lon + dlon}"})
    data = fetch(f"{_TRANSIT_BASE}/map/stops?{qs}")
    if not isinstance(data, list):
        raise ValueError("transit stops rung returned non-list")
    rows, outside, mode_filtered = [], 0, 0
    for stop in data:
        if not isinstance(stop, dict) \
                or not isinstance(stop.get("lat"), (int, float)) \
                or not isinstance(stop.get("lon"), (int, float)):
            continue
        dist = _haversine_m((lat, lon), (stop["lat"], stop["lon"]))
        if dist > radius:
            outside += 1
            continue
        stop_modes = stop.get("modes") or []
        if modes and not set(modes) & set(stop_modes):
            mode_filtered += 1
            continue
        row = _place_row(stop, "transit_stops", now)
        row["distance_m"] = round(dist, 1)
        row["description"] = stop.get("description")
        rows.append(row)
    rows.sort(key=lambda r: r["distance_m"])
    total = len(rows)
    return {"ok": True, "action": "transit_stops",
            "point": {"latitude": lat, "longitude": lon},
            "radius_m": radius, "modes": modes,
            "count": min(total, limit),
            "stops_within_radius_named": total,
            "truncated_named": total > limit,
            "outside_radius_filtered_named": outside,
            "mode_filtered_named": mode_filtered,
            "results": rows[:limit],
            "empty_named": total == 0,
            "coverage_note": (
                "Transitous coverage is GTFS-feed dependent; "
                "no stops is not proof no transit exists"),
            "provenance": _prov("transit_stops", now)}


def _transit_departures(stop_id: str, stop_name: str,
                        depart_at: str, modes: list[str],
                        limit: int, fetch: Callable,
                        now: float) -> dict:
    qs = urllib.parse.urlencode({
        "stopId": stop_id, "time": depart_at, "n": limit})
    data = fetch(f"{_TRANSIT_BASE}/stoptimes?{qs}")
    if not isinstance(data, dict):
        raise ValueError("departures rung returned non-object")
    rows, mode_filtered = [], 0
    for entry in data.get("stopTimes") or []:
        if modes and entry.get("mode") not in modes:
            mode_filtered += 1
            continue
        place = entry.get("place") or {}
        rows.append({
            "mode": entry.get("mode"),
            "route_short_name": entry.get("routeShortName"),
            "route_long_name": entry.get("routeLongName")
            or None,
            "headsign": entry.get("headsign"),
            "agency": entry.get("agencyName"),
            "departure": place.get("departure"),
            "scheduled_departure":
                place.get("scheduledDeparture"),
            "arrival": place.get("arrival"),
            "real_time": bool(entry.get("realTime")),
            "cancelled": bool(entry.get("cancelled")
                              or entry.get("tripCancelled")),
            "wheelchair_accessible":
                entry.get("wheelchairAccessible"),
            "bikes_allowed": entry.get("bikesAllowed"),
            "place": _place_row(place, "transit_departures",
                                now),
            "trip_from": (entry.get("tripFrom") or {}).get(
                "name"),
            "trip_to": (entry.get("tripTo") or {}).get("name"),
            "alerts": [
                _alert_row(a, "transit_departures", now, None)
                for a in list(entry.get("alerts") or [])
                + list(place.get("alerts") or [])][:10],
            "provenance": _prov("transit_departures", now)})
    return {"ok": True, "action": "transit_departures",
            "stop_id": stop_id, "stop_name": stop_name or None,
            "depart_at": depart_at, "modes": modes,
            "count": len(rows),
            "mode_filtered_named": mode_filtered,
            "results": rows,
            "empty_named": len(rows) == 0,
            "coverage_note": (
                "Transitous coverage is GTFS-feed dependent; "
                "no departures is not proof no service exists"),
            "provenance": _prov(
                "transit_departures", now,
                note="scheduled times unless real_time=true")}


# ── realtime alerts / vehicles / trip updates ────────────────────
# MOTIS has no standalone alerts endpoint (live-probed 2026-12-26:
# /api/v1/alerts and /api/v1/map/alerts both 404). GTFS-RT service
# alerts ride embedded on places and legs: in v6 stoptimes they
# appear on each entry's place (Amsterdam Centraal: 89 alert
# attachments over 25 departures; Paris Gare du Nord: 38), and in
# v6 plan on legs (RER B technical-problem alert, active) and
# places. map/stops carries no alerts (175 Amsterdam stops, 0).
# So transit_alerts composes stoptimes scans; an empty result is
# a named empty over the scanned departures/stops, never proof
# that no alerts exist for the stop, route, or area.
_TRANSIT_BASE_V6 = "https://api.transitous.org/api/v6"
_ALERT_CAUSES = frozenset({
    "UNKNOWN_CAUSE", "OTHER_CAUSE", "TECHNICAL_PROBLEM",
    "STRIKE", "DEMONSTRATION", "ACCIDENT", "HOLIDAY", "WEATHER",
    "MAINTENANCE", "CONSTRUCTION", "POLICE_ACTIVITY",
    "MEDICAL_EMERGENCY"})
_ALERT_EFFECTS = frozenset({
    "NO_SERVICE", "REDUCED_SERVICE", "SIGNIFICANT_DELAYS",
    "DETOUR", "ADDITIONAL_SERVICE", "MODIFIED_SERVICE",
    "OTHER_EFFECT", "UNKNOWN_EFFECT", "STOP_MOVED", "NO_EFFECT",
    "ACCESSIBILITY_ISSUE"})
_ALERT_SEVERITIES = frozenset({
    "UNKNOWN_SEVERITY", "INFO", "WARNING", "SEVERE"})
MAX_ALERT_STOPS = 5
MAX_ALERT_SCAN = 25
MAX_VEHICLE_RADIUS_M = 3000
MAX_VEHICLE_WINDOW_MIN = 30
MAX_TRIP_LEGS = 10
MAX_TRIP_STOPS = 50
_ALERT_TEXT_CAP = 1000


def _clean_alert_text(value: Any) -> tuple[str, bool]:
    """Feed text arrives as HTML with entities (live-observed);
    strip tags, unescape, collapse whitespace, cap named."""
    import html as _html
    text = _html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = " ".join(text.split())
    if len(text) > _ALERT_TEXT_CAP:
        return text[:_ALERT_TEXT_CAP], True
    return text, False


def _iso_to_epoch(value: Any) -> float | None:
    import datetime
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(
            value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(
            tzinfo=datetime.timezone.utc)
    return parsed.timestamp()


def _delay_s(actual: Any, scheduled: Any) -> int | None:
    a, s = _iso_to_epoch(actual), _iso_to_epoch(scheduled)
    if a is None or s is None:
        return None
    return int(round(a - s))


def _alert_vocab(raw: Any, vocab: frozenset,
                 unknown: str) -> tuple[str, Any]:
    """Closed vocabulary: known values pass, anything else is
    normalised to the unknown member with the raw value named,
    never silently dropped or invented."""
    if isinstance(raw, str) and raw in vocab:
        return raw, None
    return unknown, raw


def _alert_periods(raw: Any) -> tuple[list[dict], bool]:
    rows = []
    periods = raw if isinstance(raw, list) else []
    for period in periods[:10]:
        if isinstance(period, dict):
            rows.append({"start": period.get("start"),
                         "end": period.get("end")})
    return rows, len(periods) > 10


def _alert_row(raw: Any, action: str, now: float,
               depart_epoch: float | None) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    cause, cause_raw = _alert_vocab(
        raw.get("cause"), _ALERT_CAUSES, "UNKNOWN_CAUSE")
    effect, effect_raw = _alert_vocab(
        raw.get("effect"), _ALERT_EFFECTS, "UNKNOWN_EFFECT")
    severity_raw = raw.get("severityLevel")
    if severity_raw is None:
        # Live feeds overwhelmingly omit severity (229/229 probed
        # alerts); absent is named, never defaulted to INFO.
        severity, severity_absent = None, True
    else:
        severity, _ = _alert_vocab(
            severity_raw, _ALERT_SEVERITIES, "UNKNOWN_SEVERITY")
        severity_absent = False
    header, header_trunc = _clean_alert_text(
        raw.get("headerText"))
    description, desc_trunc = _clean_alert_text(
        raw.get("descriptionText"))
    impact, impact_trunc = _alert_periods(
        raw.get("impactPeriod"))
    comms, comms_trunc = _alert_periods(
        raw.get("communicationPeriod"))
    url = raw.get("url")
    url_dropped = False
    if url is not None and not (
            isinstance(url, str)
            and url.startswith(("https://", "http://"))):
        url, url_dropped = None, True
    active = None
    if impact and depart_epoch is not None:
        active = any(
            (_iso_to_epoch(p["start"]) is None
             or _iso_to_epoch(p["start"]) <= depart_epoch)
            and (_iso_to_epoch(p["end"]) is None
                 or depart_epoch <= _iso_to_epoch(p["end"]))
            for p in impact)
    return {
        "code": raw.get("code"),
        "cause": cause, "cause_raw_named": cause_raw,
        "cause_detail": raw.get("causeDetail"),
        "effect": effect, "effect_raw_named": effect_raw,
        "effect_detail": raw.get("effectDetail"),
        "severity_level": severity,
        "severity_absent_named": severity_absent,
        "header_text": header,
        "header_truncated_named": header_trunc,
        "description_text": description,
        "description_truncated_named": desc_trunc,
        "url": url, "url_dropped_named": url_dropped,
        "impact_periods": impact,
        "impact_periods_truncated_named": impact_trunc,
        "communication_periods": comms,
        "communication_periods_truncated_named": comms_trunc,
        "active_at_depart_at": active,
        "active_unknown_named": active is None,
        "provenance": _prov(action, now)}


def _alert_key(row: dict) -> tuple:
    return (row.get("code"), row["header_text"],
            row["description_text"],
            tuple((p["start"], p["end"])
                  for p in row["impact_periods"]))


def _scan_stoptimes_alerts(stop_id: str, depart_at: str,
                           scan: int, fetch: Callable,
                           now: float,
                           depart_epoch: float | None
                           ) -> tuple[dict, dict]:
    """One v6 stoptimes scan: deduped alerts with affected
    routes/modes, plus a derived disruption summary that is
    labelled derived, never presented as alerts."""
    qs = urllib.parse.urlencode({
        "stopId": stop_id, "time": depart_at, "n": scan})
    data = fetch(f"{_TRANSIT_BASE_V6}/stoptimes?{qs}")
    if not isinstance(data, dict):
        raise ValueError("alerts stoptimes rung returned "
                         "non-object")
    found: dict[tuple, dict] = {}
    cancelled = delayed = realtime = 0
    entries = data.get("stopTimes") or []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        place = entry.get("place") or {}
        if entry.get("cancelled") or entry.get("tripCancelled"):
            cancelled += 1
        if entry.get("realTime"):
            realtime += 1
        delay = _delay_s(place.get("departure"),
                         place.get("scheduledDeparture"))
        if delay is not None and delay >= 300:
            delayed += 1
        raw_alerts = list(entry.get("alerts") or []) + list(
            place.get("alerts") or [])
        for raw in raw_alerts:
            row = _alert_row(raw, "transit_alerts", now,
                             depart_epoch)
            key = _alert_key(row)
            if key not in found:
                row["affected_routes"] = []
                row["affected_modes"] = []
                row["attachments_named"] = 0
                found[key] = row
            agg = found[key]
            agg["attachments_named"] += 1
            route = entry.get("routeShortName")
            if route and route not in agg["affected_routes"] \
                    and len(agg["affected_routes"]) < 10:
                agg["affected_routes"].append(route)
            mode = entry.get("mode")
            if mode and mode not in agg["affected_modes"] \
                    and len(agg["affected_modes"]) < 10:
                agg["affected_modes"].append(mode)
    summary = {
        "departures_scanned_named": len(entries),
        "cancelled_named": cancelled,
        "delayed_300s_or_more_named": delayed,
        "real_time_named": realtime,
        "scheduled_only_named": len(entries) - realtime,
        "note": ("derived from the scanned departures; "
                 "cancellations/delays are not service "
                 "alerts and are reported separately")}
    return found, summary


def _finish_alerts(found: dict, scope: dict, route_name: str,
                   mode_list: list[str], limit: int,
                   now: float, extra: dict) -> dict:
    rows = list(found.values())
    route_filtered = mode_filtered = 0
    if route_name:
        kept = []
        for row in rows:
            if any(r.lower() == route_name.lower()
                   for r in row["affected_routes"]):
                kept.append(row)
            else:
                route_filtered += 1
        rows = kept
    if mode_list:
        kept = []
        for row in rows:
            if set(mode_list) & set(row["affected_modes"]):
                kept.append(row)
            else:
                mode_filtered += 1
        rows = kept

    def sort_key(row: dict) -> tuple:
        starts = [p["start"] for p in row["impact_periods"]
                  if p["start"]]
        active_rank = {True: 0, None: 1, False: 2}[
            row["active_at_depart_at"]]
        return (active_rank, min(starts) if starts else "")

    rows.sort(key=sort_key)
    total = len(rows)
    return {"ok": True, "action": "transit_alerts",
            "scope": scope,
            "route_filter": route_name or None,
            "modes": mode_list,
            "count": min(total, limit),
            "alerts_found_named": total,
            "active_named": sum(
                1 for r in rows
                if r["active_at_depart_at"] is True),
            "inactive_or_future_named": sum(
                1 for r in rows
                if r["active_at_depart_at"] is False),
            "active_unknown_named": sum(
                1 for r in rows
                if r["active_at_depart_at"] is None),
            "route_filtered_named": route_filtered,
            "mode_filtered_named": mode_filtered,
            "truncated_named": total > limit,
            "results": rows[:limit],
            "empty_named": total == 0,
            "coverage_note": (
                "alerts are GTFS-RT/SIRI feed attachments on "
                "scanned departures; no alerts found is not "
                "proof no alerts exist for this stop, route, "
                "or area — feeds without realtime alerts, "
                "alerts on unscanned departures, and future "
                "alerts outside the scan are all invisible "
                "here"),
            **extra,
            "provenance": _prov(
                "transit_alerts", now,
                note="MOTIS has no standalone alerts "
                     "endpoint; alerts composed from v6 "
                     "stoptimes place/leg attachments")}


def _transit_alerts_stop(stop_id: str, stop_name: str,
                         depart_at: str, route_name: str,
                         mode_list: list[str], limit: int,
                         fetch: Callable, now: float) -> dict:
    found, summary = _scan_stoptimes_alerts(
        stop_id, depart_at, MAX_ALERT_SCAN, fetch, now,
        _iso_to_epoch(depart_at))
    return _finish_alerts(
        found, {"kind": "stop", "stop_id": stop_id,
                "stop_name": stop_name or None,
                "depart_at": depart_at},
        route_name, mode_list, limit, now,
        {"disruption_summary_derived": summary})


def _transit_alerts_area(lat: float, lon: float, radius: int,
                         depart_at: str, route_name: str,
                         mode_list: list[str], limit: int,
                         fetch: Callable, now: float) -> dict:
    stops_out = _transit_stops(lat, lon, radius, [],
                               MAX_ALERT_STOPS, fetch, now)
    sampled = [r for r in stops_out["results"]
               if r.get("stop_id")]
    found: dict[tuple, dict] = {}
    summaries, failed = [], []
    for stop in sampled:
        try:
            stop_found, summary = _scan_stoptimes_alerts(
                stop["stop_id"], depart_at, 10, fetch, now,
                _iso_to_epoch(depart_at))
        except Exception as exc:  # per-stop rung named
            failed.append({"stop_id": stop["stop_id"],
                           "stop_name": stop.get("name"),
                           "error": str(exc)})
            continue
        summary["stop_id"] = stop["stop_id"]
        summary["stop_name"] = stop.get("name")
        summaries.append(summary)
        for key, row in stop_found.items():
            if key not in found:
                row["affected_stops"] = []
                found[key] = row
            agg = found[key]
            if agg is not row:
                agg["attachments_named"] += \
                    row["attachments_named"]
                for field in ("affected_routes",
                              "affected_modes"):
                    for value in row[field]:
                        if value not in agg[field] and \
                                len(agg[field]) < 10:
                            agg[field].append(value)
            name = stop.get("name")
            if name and name not in agg["affected_stops"] \
                    and len(agg["affected_stops"]) < 10:
                agg["affected_stops"].append(name)
    if sampled and len(failed) == len(sampled):
        return _rung("transit_alerts area scan failed for "
                     f"every sampled stop: {failed}")
    return _finish_alerts(
        found, {"kind": "area", "latitude": lat,
                "longitude": lon, "radius_m": radius,
                "depart_at": depart_at},
        route_name, mode_list, limit, now,
        {"stops_within_radius_named":
             stops_out["stops_within_radius_named"],
         "stops_sampled_named": len(sampled),
         "stops_sample_cap_named": MAX_ALERT_STOPS,
         "sampling_gap_note": (
             "only the nearest sampled stops were scanned; "
             "alerts at other stops in the radius are not "
             "covered"),
         "failed_stops_named": failed,
         "disruption_summaries_derived": summaries})


def _transit_vehicles(lat: float, lon: float, radius: int,
                      depart_at: str, window_min: int,
                      mode_list: list[str], limit: int,
                      fetch: Callable, now: float) -> dict:
    import datetime
    start = _iso_to_epoch(depart_at)
    end = datetime.datetime.fromtimestamp(
        start + window_min * 60,
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dlat = radius / 111320.0
    coslat = max(0.01, abs(math.cos(math.radians(lat))))
    dlon = radius / (111320.0 * coslat)
    qs = urllib.parse.urlencode({
        "min": f"{lat - dlat},{lon - dlon}",
        "max": f"{lat + dlat},{lon + dlon}",
        "zoom": 15, "startTime": depart_at, "endTime": end})
    data = fetch(f"{_TRANSIT_BASE}/map/trips?{qs}")
    if not isinstance(data, list):
        raise ValueError("vehicles map/trips rung returned "
                         "non-list")
    rows, mode_filtered, outside = [], 0, 0
    for seg in data:
        if not isinstance(seg, dict):
            continue
        if mode_list and seg.get("mode") not in mode_list:
            mode_filtered += 1
            continue
        from_place = seg.get("from") or {}
        to_place = seg.get("to") or {}
        near = False
        for place in (from_place, to_place):
            if isinstance(place.get("lat"), (int, float)) \
                    and isinstance(place.get("lon"),
                                   (int, float)) \
                    and _haversine_m(
                        (lat, lon),
                        (place["lat"], place["lon"])) \
                    <= radius:
                near = True
        if not near:
            outside += 1
            continue
        trips = seg.get("trips") or []
        rows.append({
            "mode": seg.get("mode"),
            "route_short_names": [
                t.get("routeShortName") for t in trips[:5]
                if isinstance(t, dict)],
            "trip_ids": [t.get("tripId") for t in trips[:5]
                         if isinstance(t, dict)],
            "trips_truncated_named": len(trips) > 5,
            "from": _place_row(from_place,
                               "transit_vehicles", now),
            "to": _place_row(to_place,
                             "transit_vehicles", now),
            "departure": seg.get("departure"),
            "scheduled_departure":
                seg.get("scheduledDeparture"),
            "departure_delay_s": _delay_s(
                seg.get("departure"),
                seg.get("scheduledDeparture")),
            "arrival": seg.get("arrival"),
            "scheduled_arrival": seg.get("scheduledArrival"),
            "arrival_delay_s": _delay_s(
                seg.get("arrival"),
                seg.get("scheduledArrival")),
            "real_time": bool(seg.get("realTime")),
            "segment_distance_m": seg.get("distance"),
            "polyline_omitted_named": bool(
                seg.get("polyline")),
            "provenance": _prov("transit_vehicles", now)})
    rows.sort(key=lambda r: r["departure"] or "")
    total = len(rows)
    return {"ok": True, "action": "transit_vehicles",
            "point": {"latitude": lat, "longitude": lon},
            "radius_m": radius, "window_start": depart_at,
            "window_end": end, "window_minutes": window_min,
            "modes": mode_list,
            "count": min(total, limit),
            "segments_found_named": total,
            "segments_returned_by_rung_named": len(data),
            "mode_filtered_named": mode_filtered,
            "outside_radius_filtered_named": outside,
            "truncated_named": total > limit,
            "real_time_named": sum(
                1 for r in rows if r["real_time"]),
            "results": rows[:limit],
            "empty_named": total == 0,
            "position_honesty_note": (
                "map/trips segments are scheduled/realtime "
                "trip legs between stops in the window, not "
                "GPS vehicle positions; no vehicle id, "
                "occupancy, or exact position is in this "
                "rung, and real_time=false segments are "
                "pure schedule"),
            "coverage_note": (
                "Transitous coverage is GTFS-feed dependent; "
                "no segments is not proof no vehicles run "
                "here"),
            "provenance": _prov("transit_vehicles", now)}


def _trip_place_row(place: Any, now: float) -> dict:
    place = place if isinstance(place, dict) else {}
    row = _place_row(place, "transit_trip", now)
    row.update({
        "arrival": place.get("arrival"),
        "scheduled_arrival": place.get("scheduledArrival"),
        "arrival_delay_s": _delay_s(
            place.get("arrival"),
            place.get("scheduledArrival")),
        "departure": place.get("departure"),
        "scheduled_departure":
            place.get("scheduledDeparture"),
        "departure_delay_s": _delay_s(
            place.get("departure"),
            place.get("scheduledDeparture")),
        "cancelled": bool(place.get("cancelled")),
        "arrival_timestamp_reason":
            place.get("arrivalTimestampReason"),
        "departure_timestamp_reason":
            place.get("departureTimestampReason"),
        "pickup_type": place.get("pickupType"),
        "dropoff_type": place.get("dropoffType")})
    return row


def _transit_trip(trip_id: str, fetch: Callable,
                  now: float) -> dict:
    qs = urllib.parse.urlencode({"tripId": trip_id})
    data = fetch(f"{_TRANSIT_BASE_V6}/trip?{qs}")
    if not isinstance(data, dict):
        raise ValueError("trip rung returned non-object")
    raw_legs = data.get("legs") or []
    legs = []
    for leg in raw_legs[:MAX_TRIP_LEGS]:
        stops = leg.get("intermediateStops") or []
        legs.append({
            "mode": leg.get("mode"),
            "route_short_name": leg.get("routeShortName"),
            "route_long_name": leg.get("routeLongName")
            or None,
            "headsign": leg.get("headsign"),
            "agency": leg.get("agencyName"),
            "trip_id": leg.get("tripId"),
            "start_time": leg.get("startTime"),
            "end_time": leg.get("endTime"),
            "scheduled_start_time":
                leg.get("scheduledStartTime"),
            "scheduled_end_time":
                leg.get("scheduledEndTime"),
            "start_delay_s": _delay_s(
                leg.get("startTime"),
                leg.get("scheduledStartTime")),
            "duration_s": leg.get("duration"),
            "real_time": bool(leg.get("realTime")),
            "scheduled": leg.get("scheduled"),
            "cancelled": bool(leg.get("cancelled")),
            "from": _trip_place_row(leg.get("from"), now),
            "to": _trip_place_row(leg.get("to"), now),
            "intermediate_stops": [
                _trip_place_row(s, now)
                for s in stops[:MAX_TRIP_STOPS]],
            "intermediate_stops_truncated_named":
                len(stops) > MAX_TRIP_STOPS,
            "alerts": [
                _alert_row(a, "transit_trip", now, None)
                for a in (leg.get("alerts") or [])[:10]],
            "alerts_truncated_named":
                len(leg.get("alerts") or []) > 10,
            "provenance": _prov("transit_trip", now)})
    return {"ok": True, "action": "transit_trip",
            "trip_id": trip_id,
            "duration_s": data.get("duration"),
            "start_time": data.get("startTime"),
            "end_time": data.get("endTime"),
            "transfers": data.get("transfers"),
            "count": len(legs),
            "legs_returned_by_rung_named": len(raw_legs),
            "legs_truncated_named":
                len(raw_legs) > MAX_TRIP_LEGS,
            "legs": legs,
            "empty_named": len(legs) == 0,
            "coverage_note": (
                "trip ids are feed- and date-scoped; an "
                "unknown or expired trip id is a rung "
                "failure, never proof the trip did not run"),
            "provenance": _prov(
                "transit_trip", now,
                note="scheduled times unless a leg/place "
                     "carries real_time or a predicted "
                     "timestamp reason")}


# ── disruption reroute over the MOTIS plan pool ──────────────────
# One plan request (the existing transit_route rung, pool capped
# at MAX_ITINERARIES); disruption filtering/scoring is local and
# derived, labelled as such. MOTIS plan takes no exclusion list
# through this organ, so an alternative MOTIS did not return is
# invisible: that gap is named in every result, and an
# all-disrupted or empty pool is reported, never papered over
# with invented service.
MAX_DISRUPTION_ENTRIES = 20
MAX_DELAY_THRESHOLD_S = 7200
_REROUTE_WEIGHTS = {
    "transfer_penalty_s": 300,
    "walking_duration_factor": 0.5,
    "delay_over_threshold_base_s": 300,
    "scheduled_only_leg_risk_s": 60,
    "alert_penalty_s": {"SEVERE": 900, "WARNING": 450,
                        "INFO": 120, "UNKNOWN_SEVERITY": 300,
                        "absent_named": 300},
    "alert_effect_bonus_s": {"NO_SERVICE": 900,
                             "SIGNIFICANT_DELAYS": 450,
                             "REDUCED_SERVICE": 300,
                             "DETOUR": 180},
    "alert_penalty_cap_s": 1800,
}


def _parse_csv_list(name: str, value: Any, max_chars: int,
                    no_whitespace: bool = False) -> list | dict:
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return []
    if isinstance(value, (list, tuple)):
        parts = [str(v).strip() for v in value]
    elif isinstance(value, str):
        parts = [v.strip() for v in value.split(",")]
    else:
        return _bad(f"{name} must be a comma-separated string")
    parts = [v for v in parts if v]
    if len(parts) > MAX_DISRUPTION_ENTRIES:
        return _bad(f"{name} must be <="
                    f"{MAX_DISRUPTION_ENTRIES} entries, got "
                    f"{len(parts)} (refused, not truncated)")
    for part in parts:
        if len(part) > max_chars:
            return _bad(f"{name} entry must be <= {max_chars} "
                        f"chars: {part[:40]!r}...")
        if no_whitespace and any(c.isspace() for c in part):
            return _bad(f"{name} entry {part!r} must have no "
                        "whitespace (ids, not names)")
    if len(parts) != len(set(parts)):
        return _bad(f"{name} must not repeat entries")
    return parts


def _parse_vocab_list(name: str, value: Any,
                      vocab: frozenset) -> list | dict:
    parts = _parse_csv_list(name, value, 40)
    if isinstance(parts, dict):
        return parts
    parts = [v.upper().replace(" ", "_") for v in parts]
    bad = [v for v in parts if v not in vocab]
    if bad:
        return _bad(f"unknown {name} value(s) {bad}; "
                    "vocabulary: " + ",".join(sorted(vocab)))
    if len(parts) != len(set(parts)):
        return _bad(f"{name} must not repeat entries")
    return parts


def _parse_bool(name: str, value: Any,
                default: bool = True) -> bool | dict:
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
    return _bad(f"{name} must be true or false, got {value!r}")


def _leg_disruptions(leg: dict, cancelled_trips: list,
                     cancelled_routes: list,
                     cancelled_stops: list,
                     severities: list,
                     effects: list) -> list[dict]:
    """Hard disruption reasons for one leg, each named with the
    input that matched. Alert filters only hard-match when the
    caller supplied them; unfiltered alerts are soft penalty."""
    reasons = []
    if leg.get("cancelled"):
        reasons.append({"kind": "leg_cancelled_by_feed",
                        "matched": leg.get("trip_id")})
    if leg.get("trip_id") and \
            leg["trip_id"] in cancelled_trips:
        reasons.append({"kind": "cancelled_trip",
                        "matched": leg["trip_id"]})
    route_keys = {str(leg.get(k)).lower() for k in
                  ("route_short_name", "route_long_name",
                   "route_id") if leg.get(k)}
    for route in cancelled_routes:
        if route.lower() in route_keys:
            reasons.append({"kind": "cancelled_route",
                            "matched": route})
    places = [leg.get("from") or {}, leg.get("to") or {}] + \
        list(leg.get("intermediate_stops") or [])
    stop_keys = set()
    for place in places:
        for key in ("stop_id", "parent_id", "name"):
            if place.get(key):
                stop_keys.add(str(place[key]).lower())
    for stop in cancelled_stops:
        if stop.lower() in stop_keys:
            reasons.append({"kind": "cancelled_stop",
                            "matched": stop})
    for alert in leg.get("alerts") or []:
        if severities and alert.get("severity_level") \
                in severities:
            reasons.append({
                "kind": "alert_severity_filter",
                "matched": alert["severity_level"],
                "alert_header": alert.get("header_text")})
        if effects and alert.get("effect") in effects:
            reasons.append({
                "kind": "alert_effect_filter",
                "matched": alert["effect"],
                "alert_header": alert.get("header_text")})
    return reasons


def _score_itinerary(itin: dict, depart_epoch: float | None,
                     delay_threshold_s: int,
                     now: float) -> dict:
    legs = itin.get("legs") or []
    walking_m = walking_s = 0.0
    delay_risk = alert_penalty = 0
    realtime_legs = scheduled_only = delay_unknown = 0
    max_delay = None
    for leg in legs:
        if (leg.get("mode") or "").upper() == "WALK":
            walking_m += leg.get("distance_m") or 0
            walking_s += leg.get("duration_s") or 0
            continue
        if leg.get("real_time"):
            realtime_legs += 1
        else:
            scheduled_only += 1
        delays = [d for d in (
            _delay_s(leg.get("start_time"),
                     leg.get("scheduled_start_time")),
            _delay_s(leg.get("end_time"),
                     leg.get("scheduled_end_time")))
            if d is not None]
        if delays:
            leg_delay = max(delays)
            max_delay = leg_delay if max_delay is None \
                else max(max_delay, leg_delay)
            if leg_delay >= delay_threshold_s and \
                    leg_delay > 0:
                delay_risk += (
                    _REROUTE_WEIGHTS[
                        "delay_over_threshold_base_s"]
                    + (leg_delay - delay_threshold_s))
        elif leg.get("real_time"):
            delay_unknown += 1
        for alert in leg.get("alerts") or []:
            sev = alert.get("severity_level")
            alert_penalty += _REROUTE_WEIGHTS[
                "alert_penalty_s"][
                    sev if sev else "absent_named"]
            alert_penalty += _REROUTE_WEIGHTS[
                "alert_effect_bonus_s"].get(
                    alert.get("effect"), 0)
    alert_penalty = min(
        alert_penalty,
        _REROUTE_WEIGHTS["alert_penalty_cap_s"])
    scheduled_risk = scheduled_only * _REROUTE_WEIGHTS[
        "scheduled_only_leg_risk_s"]
    arrival_epoch = _iso_to_epoch(itin.get("end_time"))
    elapsed = None
    if arrival_epoch is not None and depart_epoch is not None:
        elapsed = int(round(arrival_epoch - depart_epoch))
    base = elapsed if elapsed is not None \
        else (itin.get("duration_s") or 0)
    transfers = itin.get("transfers")
    transfer_penalty = (transfers or 0) * _REROUTE_WEIGHTS[
        "transfer_penalty_s"]
    walking_penalty = int(round(
        walking_s * _REROUTE_WEIGHTS[
            "walking_duration_factor"]))
    disruption_penalty = delay_risk + alert_penalty \
        + scheduled_risk
    return {
        "score_s": int(base + transfer_penalty
                       + walking_penalty
                       + disruption_penalty),
        "elapsed_to_arrival_s": elapsed,
        "duration_s": itin.get("duration_s"),
        "arrival": itin.get("end_time"),
        "departure": itin.get("start_time"),
        "transfers": transfers,
        "transfer_penalty_s": transfer_penalty,
        "walking_distance_m": round(walking_m, 1),
        "walking_duration_s": int(walking_s),
        "walking_penalty_s": walking_penalty,
        "delay_risk_penalty_s": delay_risk,
        "max_leg_delay_s": max_delay,
        "delay_unknown_realtime_legs_named": delay_unknown,
        "alert_penalty_s": alert_penalty,
        "scheduled_only_risk_penalty_s": scheduled_risk,
        "disruption_penalty_s": disruption_penalty,
        "real_time_legs_named": realtime_legs,
        "scheduled_only_legs_named": scheduled_only,
        "time_basis": ("real_time legs carry predicted times; "
                       "scheduled_only legs are timetable "
                       "only and their delay is unknown, "
                       "penalised as risk, never assumed "
                       "on time"),
        "provenance": _prov(
            "transit_reroute", now,
            note="derived local score over MOTIS plan pool; "
                 "weights in scoring_weights")}


def _transit_reroute(origin_pt: tuple, dest_pt: tuple,
                     origin_name: str, dest_name: str,
                     depart_at: str, modes: list[str],
                     limit: int, disruption: dict,
                     fetch: Callable, now: float) -> dict:
    pool = _transit_route(
        origin_pt, dest_pt, origin_name, dest_name, depart_at,
        modes, MAX_ITINERARIES, fetch, now)
    itineraries = pool["itineraries"]
    depart_epoch = _iso_to_epoch(depart_at)
    scored = []
    for index, itin in enumerate(itineraries):
        leg_reasons = []
        for leg_index, leg in enumerate(itin["legs"]):
            reasons = _leg_disruptions(
                leg, disruption["cancelled_trips"],
                disruption["cancelled_routes"],
                disruption["cancelled_stops"],
                disruption["alert_severities"],
                disruption["alert_effects"])
            if reasons:
                leg_reasons.append({
                    "leg_index": leg_index,
                    "mode": leg.get("mode"),
                    "route_short_name":
                        leg.get("route_short_name"),
                    "trip_id": leg.get("trip_id"),
                    "reasons": reasons,
                    "provenance": _prov(
                        "transit_reroute", now)})
        score = _score_itinerary(
            itin, depart_epoch,
            disruption["delay_threshold_s"], now)
        if leg_reasons and not disruption["exclude_disrupted"]:
            # Penalise-instead-of-exclude mode: hard reasons
            # become a heavy named penalty, never silent.
            score["hard_disruption_penalty_s"] = \
                3600 * len(leg_reasons)
            score["score_s"] += \
                score["hard_disruption_penalty_s"]
            score["disruption_penalty_s"] += \
                score["hard_disruption_penalty_s"]
        else:
            score["hard_disruption_penalty_s"] = 0
        scored.append({
            "pool_index": index,
            "disrupted_named": bool(leg_reasons),
            "disrupted_legs": leg_reasons,
            "score": score,
            "itinerary": itin,
            "provenance": _prov("transit_reroute", now)})
    # Baseline: earliest arrival in the unfiltered pool (ties:
    # shorter duration), whether or not it is disrupted.
    baseline = None
    if scored:
        baseline = min(scored, key=lambda r: (
            r["score"]["arrival"] or "9999",
            r["score"]["duration_s"] or 10 ** 9,
            r["pool_index"]))
    excluded = [r for r in scored if r["disrupted_named"]
                and disruption["exclude_disrupted"]]
    excluded_idx = {r["pool_index"] for r in excluded}
    candidates = [r for r in scored
                  if r["pool_index"] not in excluded_idx]
    candidates.sort(key=lambda r: (r["score"]["score_s"],
                                   r["score"]["arrival"]
                                   or "9999",
                                   r["pool_index"]))
    alternatives = []
    for rank, row in enumerate(candidates[:limit], 1):
        out = dict(row)
        out["rank"] = rank
        out["is_baseline_named"] = baseline is not None and \
            row["pool_index"] == baseline["pool_index"]
        alternatives.append(out)
    delta = None
    if baseline is not None and alternatives:
        best, base = alternatives[0]["score"], \
            baseline["score"]
        def _diff(key):
            if best.get(key) is None or \
                    base.get(key) is None:
                return None
            return best[key] - base[key]
        arrival_delta = None
        b_arr = _iso_to_epoch(best["arrival"])
        base_arr = _iso_to_epoch(base["arrival"])
        if b_arr is not None and base_arr is not None:
            arrival_delta = int(round(b_arr - base_arr))
        delta = {
            "best_is_baseline_named":
                alternatives[0]["is_baseline_named"],
            "arrival_delta_s": arrival_delta,
            "duration_delta_s": _diff("duration_s"),
            "elapsed_to_arrival_delta_s":
                _diff("elapsed_to_arrival_s"),
            "transfers_delta": _diff("transfers"),
            "walking_distance_delta_m":
                _diff("walking_distance_m"),
            "walking_duration_delta_s":
                _diff("walking_duration_s"),
            "score_delta_s": _diff("score_s"),
            "disruption_penalty_delta_s":
                _diff("disruption_penalty_s"),
            "note": ("positive = reroute costs more than the "
                     "earliest-arrival baseline; zero with "
                     "best_is_baseline_named means the "
                     "baseline already survives the "
                     "disruption inputs"),
            "provenance": _prov("transit_reroute", now)}
    all_disrupted = bool(scored) and not candidates
    return {
        "ok": True, "action": "transit_reroute",
        "origin": pool["origin"],
        "destination": pool["destination"],
        "depart_at": depart_at, "modes": modes,
        "disruption_inputs": disruption,
        "scoring_weights": _REROUTE_WEIGHTS,
        "pool_itineraries_named": len(scored),
        "pool_returned_by_rung_named":
            pool["itineraries_returned_by_rung_named"],
        "pool_cap_named": MAX_ITINERARIES,
        "baseline": (None if baseline is None else {
            "pool_index": baseline["pool_index"],
            "disrupted_named": baseline["disrupted_named"],
            "disrupted_legs": baseline["disrupted_legs"],
            "score": baseline["score"],
            "itinerary": baseline["itinerary"],
            "definition": ("earliest-arrival itinerary in "
                           "the unfiltered MOTIS pool"),
            "provenance": _prov("transit_reroute", now)}),
        "count": len(alternatives),
        "alternatives": alternatives,
        "alternatives_truncated_named":
            len(candidates) > limit,
        "excluded_count_named": len(excluded),
        "excluded": excluded,
        "empty_named": len(scored) == 0,
        "all_disrupted_named": all_disrupted,
        "baseline_vs_reroute_delta": delta,
        "coverage_note": (
            "alternatives are filtered/scored locally over "
            "the itineraries MOTIS returned for this "
            "departure; no exclusion list is sent to MOTIS, "
            "so a clean alternative outside the returned "
            "pool is invisible here. Empty or all-disrupted "
            "is not proof no service exists and no service "
            "is invented. Transitous coverage is GTFS-feed "
            "dependent; alerts are feed attachments and "
            "their absence is not proof of no disruption"),
        "provenance": _prov(
            "transit_reroute", now,
            note="one MOTIS plan request via transit_route "
                 "rung; scoring/filtering derived locally")}



# ── transit reroute watch: caller-owned change detection ─────────
# One poll of the transit_reroute organ compared against a
# caller-supplied previous receipt/snapshot. The organ keeps no
# watch state: persistence is the caller's, delivery is the
# receipt in this response only (no external send is made or
# claimed), and a hash receipt binds spec + previous + current
# snapshot + emitted events so the next poll can prove what it
# compared against. Absence from the MOTIS pool is named as
# absence, never upgraded to a cancellation; empty,
# all-disrupted, and rung-down are three distinct named states.
MAX_WATCH_PREVIOUS_CHARS = 200_000
MAX_WATCH_WINDOW_S = 48 * 3600
MAX_WATCH_THRESHOLD_MINUTES = 1440
MAX_WATCH_SNAPSHOT_ENTRIES = 200
WATCH_EVENTS = ("best_changed", "arrival_slipped",
                "watched_cancelled", "new_alert", "recovered",
                "no_change", "rung_down",
                "baseline_established")
_WATCH_DELIVERY = "receipt_only_no_external_send"
_SEVERITY_RANK = {None: 0, "UNKNOWN_SEVERITY": 0, "INFO": 1,
                  "WARNING": 2, "SEVERE": 3}
_CANCEL_REASON_KINDS = frozenset({
    "leg_cancelled_by_feed", "cancelled_trip",
    "cancelled_route", "cancelled_stop"})


def _watch_prov(note: str) -> dict[str, Any]:
    # Snapshot provenance carries no retrieved_at: the snapshot
    # is hashed into the receipt, and identical polls must hash
    # identically. The full current_reroute rows keep timed
    # provenance; the receipt carries issued_at_epoch outside
    # the hash.
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch",
            "source": _SOURCES["transit_reroute_watch"],
            "note": note}


def _canonical_hash(obj: Any) -> str:
    import hashlib
    raw = json.dumps(obj, sort_keys=True,
                     separators=(",", ":"),
                     ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse_watch_time(name: str, value: Any) -> str | dict:
    """Timezone-aware ISO8601 or a named refusal. Watch times
    are never defaulted and never naive: a change comparison
    across an ambiguous local time is meaningless."""
    import datetime
    if not isinstance(value, str) or not value.strip():
        return _bad(f"{name} is required as ISO8601 with a "
                    "timezone (Z or +HH:MM)")
    text = value.strip()
    if len(text) > 40:
        return _bad(f"{name} must be <= 40 chars ISO8601")
    try:
        parsed = datetime.datetime.fromisoformat(
            text.replace("Z", "+00:00"))
    except ValueError:
        return _bad(f"{name} {text!r} is not ISO8601; use "
                    "2026-12-28T10:00:00Z")
    if parsed.tzinfo is None:
        return _bad(f"{name} must carry a timezone (Z or "
                    "+HH:MM); a naive local time is ambiguous")
    return parsed.astimezone(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _tz_aware(value: Any) -> bool:
    import datetime
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = datetime.datetime.fromisoformat(
            value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _itinerary_identity(itin: dict) -> dict[str, Any]:
    legs = []
    routes, trips = [], []
    for leg in itin.get("legs") or []:
        legs.append([
            leg.get("mode"), leg.get("route_short_name"),
            leg.get("route_id"), leg.get("trip_id"),
            leg.get("scheduled_start_time")
            or leg.get("start_time"),
            (leg.get("from") or {}).get("stop_id")
            or (leg.get("from") or {}).get("name"),
            (leg.get("to") or {}).get("stop_id")
            or (leg.get("to") or {}).get("name")])
        if leg.get("route_short_name"):
            routes.append(leg["route_short_name"])
        if leg.get("trip_id"):
            trips.append(leg["trip_id"])
    return {
        "identity_hash": _canonical_hash(legs),
        "label": "+".join(routes) if routes else "walk",
        "routes": routes, "trip_ids": trips,
        "departure": itin.get("start_time"),
        "arrival": itin.get("end_time")}


def _snapshot_from_reroute(reroute: dict,
                           window_end_epoch: float | None,
                           derived_note: str) -> dict[str, Any]:
    alternatives = reroute.get("alternatives") or []
    excluded = reroute.get("excluded") or []
    within, outside = [], 0
    for row in alternatives:
        dep = _iso_to_epoch(
            (row.get("itinerary") or {}).get("start_time"))
        if window_end_epoch is not None and (
                dep is None or dep > window_end_epoch):
            outside += 1
        else:
            within.append(row)
    best = None
    if within:
        row = within[0]
        ident = _itinerary_identity(row["itinerary"])
        score = row.get("score") or {}
        best = {**ident,
                "score_s": score.get("score_s"),
                "max_leg_delay_s":
                    score.get("max_leg_delay_s"),
                "disrupted_named":
                    bool(row.get("disrupted_named")),
                "rank": row.get("rank"),
                "arrival_timezone_absent_named":
                    not _tz_aware(ident["arrival"]),
                "provenance": _watch_prov(derived_note)}
    excluded_rows, disrupted_rows, pool_rows = [], [], []
    for row in alternatives + excluded:
        ident = _itinerary_identity(row["itinerary"])
        reasons = [r for leg in row.get("disrupted_legs") or []
                   for r in leg.get("reasons") or []]
        pool_rows.append({
            "identity_hash": ident["identity_hash"],
            "label": ident["label"],
            "routes": ident["routes"],
            "trip_ids": ident["trip_ids"],
            "excluded_named": row in excluded,
            "provenance": _watch_prov(derived_note)})
        if reasons:
            disrupted_rows.append({
                "identity_hash": ident["identity_hash"],
                "label": ident["label"],
                "routes": ident["routes"],
                "trip_ids": ident["trip_ids"],
                "excluded_named": row in excluded,
                "reason_kinds": [r.get("kind")
                                 for r in reasons],
                "reasons": reasons,
                "provenance": _watch_prov(derived_note)})
    for row in excluded:
        ident = _itinerary_identity(row["itinerary"])
        excluded_rows.append({
            "identity_hash": ident["identity_hash"],
            "label": ident["label"],
            "routes": ident["routes"],
            "trip_ids": ident["trip_ids"],
            "arrival": ident["arrival"],
            "provenance": _watch_prov(derived_note)})
    alerts: dict[str, dict] = {}
    rows = list(alternatives) + list(excluded)
    if reroute.get("baseline"):
        rows.append(reroute["baseline"])
    for row in rows:
        for leg in (row.get("itinerary") or {}).get(
                "legs") or []:
            for alert in leg.get("alerts") or []:
                key = _canonical_hash([
                    alert.get("code"),
                    alert.get("header_text"),
                    alert.get("description_text"),
                    alert.get("effect"),
                    alert.get("severity_level")])
                if key not in alerts:
                    alerts[key] = {
                        "alert_key": key,
                        "code": alert.get("code"),
                        "severity_level":
                            alert.get("severity_level"),
                        "severity_absent_named": bool(
                            alert.get(
                                "severity_absent_named")),
                        "effect": alert.get("effect"),
                        "header_text":
                            alert.get("header_text"),
                        "provenance": _watch_prov(
                            derived_note)}
    baseline = reroute.get("baseline")
    baseline_ident = (_itinerary_identity(baseline["itinerary"])
                      if baseline else None)
    return {
        "best": best,
        "best_outside_window_named": bool(
            alternatives and not within),
        "alternatives_outside_window_named": outside,
        "excluded_identities": sorted(
            r["identity_hash"] for r in excluded_rows),
        "excluded_rows": excluded_rows,
        "disrupted_rows": disrupted_rows,
        "pool_rows": pool_rows,
        "alerts": [alerts[k] for k in sorted(alerts)],
        "pool_itineraries_named":
            reroute.get("pool_itineraries_named"),
        "empty_named": bool(reroute.get("empty_named")),
        "all_disrupted_named": bool(
            reroute.get("all_disrupted_named")),
        "baseline_identity_hash": (
            baseline_ident["identity_hash"]
            if baseline_ident else None),
        "baseline_arrival": (
            baseline_ident["arrival"]
            if baseline_ident else None),
        "provenance": _watch_prov(derived_note)}


def _validate_snapshot(snapshot: Any) -> dict | None:
    """None when valid, else the bad_input refusal. Caller
    snapshots are untrusted input: caps and timezone-aware
    times are enforced named, never repaired silently."""
    if not isinstance(snapshot, dict):
        return _bad("previous snapshot must be an object")
    best = snapshot.get("best")
    if best is not None:
        if not isinstance(best, dict):
            return _bad("previous snapshot best must be an "
                        "object or null")
        for field in ("arrival", "departure"):
            value = best.get(field)
            if value is not None and not _tz_aware(value):
                return _bad(
                    f"previous snapshot best {field} must "
                    "carry a timezone (Z or +HH:MM), got "
                    f"{value!r}")
    for field in ("excluded_identities", "excluded_rows",
                  "disrupted_rows", "pool_rows", "alerts"):
        value = snapshot.get(field) or []
        if not isinstance(value, list) or \
                len(value) > MAX_WATCH_SNAPSHOT_ENTRIES:
            return _bad(
                f"previous snapshot {field} must be a list "
                f"of <= {MAX_WATCH_SNAPSHOT_ENTRIES} entries "
                "(refused, not truncated)")
    return None


def _parse_previous(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, error). Accepts a watch receipt, a
    whole previous watch result, a transit_reroute result, or
    a bare snapshot, as a dict or a JSON string."""
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return None, None, None, False, False, None
    obj = previous
    if isinstance(previous, str):
        if len(previous) > MAX_WATCH_PREVIOUS_CHARS:
            return (None, None, None, True, False, _bad(
                f"previous must be <= "
                f"{MAX_WATCH_PREVIOUS_CHARS} chars (refused, "
                "not truncated)"))
        try:
            obj = json.loads(previous)
        except ValueError:
            return (None, None, None, True, False, _bad(
                "previous must be a JSON string carrying a "
                "watch receipt/snapshot or a transit_reroute "
                "result"))
    if not isinstance(obj, dict):
        return (None, None, None, True, False, _bad(
            "previous must be an object or JSON string"))
    if len(json.dumps(obj, default=str)) \
            > MAX_WATCH_PREVIOUS_CHARS:
        return (None, None, None, True, False, _bad(
            f"previous must be <= {MAX_WATCH_PREVIOUS_CHARS} "
            "chars serialised (refused, not truncated)"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") == \
        "transit_reroute_watch" else obj
    if isinstance(receipt, dict) and \
            receipt.get("receipt_hash"):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, _bad(
                "previous receipt hash mismatch: the receipt "
                "does not bind its spec/previous/snapshot/"
                "events (tampered or mismatched receipt "
                "refused named)"))
        snapshot = receipt.get("snapshot")
        if snapshot is not None:
            error = _validate_snapshot(snapshot)
            if error:
                return (None, None, None, True, False, error)
        return (snapshot, previous_hash, receipt.get("spec"),
                True, bool(receipt.get("rung_down_named")),
                None)
    if obj.get("action") == "transit_reroute" and \
            "alternatives" in obj:
        snapshot = _snapshot_from_reroute(
            obj, None,
            "derived from caller-supplied previous "
            "transit_reroute result")
        return snapshot, previous_hash, None, True, False, None
    if "best" in obj or "excluded_identities" in obj:
        error = _validate_snapshot(obj)
        if error:
            return (None, None, None, True, False, error)
        return obj, previous_hash, None, True, False, None
    return (None, None, None, True, False, _bad(
        "previous is not a watch receipt, a "
        "transit_reroute_watch result, a transit_reroute "
        "result, or a snapshot with best/excluded_identities"))


def _watch_finish(spec: dict, previous: tuple,
                  reroute: dict | None, rung_error: str | None,
                  now: float) -> dict[str, Any]:
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, _error) = previous
    thresholds = spec["thresholds"]
    window_end_epoch = _iso_to_epoch(
        spec.get("depart_window_end"))
    current = None
    if reroute is not None:
        current = _snapshot_from_reroute(
            reroute, window_end_epoch,
            "derived from this poll's transit_reroute pool")
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        events.append({"event": name, **detail,
                       "provenance": _watch_prov(
                           "change comparison over caller-"
                           "supplied previous vs this poll")})

    new_alerts_below = 0
    watched_status: list[dict[str, Any]] = []
    if rung_error is not None:
        # Rung failure is its own named state: no comparison is
        # claimed, no_change is never emitted here, and the
        # previous best is carried named so the caller can see
        # what remains unrefreshed.
        emit("rung_down", error=rung_error,
             previous_best_carried_named=(
                 (prev_snapshot or {}).get("best")),
             comparison_claimed_named=False)
    elif not present or prev_snapshot is None:
        if prev_rung_down and current and current["best"]:
            emit("recovered",
                 detail="previous poll was rung_down; this "
                        "poll returned a best alternative",
                 current_best=current["best"])
        else:
            emit("baseline_established",
                 detail="no comparable previous snapshot; "
                        "this receipt is the baseline the "
                        "caller stores for the next poll",
                 previous_present_named=present)
    else:
        prev_best = prev_snapshot.get("best")
        curr_best = current["best"]
        prev_id = (prev_best or {}).get("identity_hash")
        curr_id = (curr_best or {}).get("identity_hash")
        if prev_id != curr_id:
            emit("best_changed",
                 previous_best=prev_best,
                 current_best=curr_best,
                 previous_empty_named=bool(
                     prev_snapshot.get("empty_named")),
                 previous_all_disrupted_named=bool(
                     prev_snapshot.get(
                         "all_disrupted_named")),
                 current_empty_named=current["empty_named"],
                 current_all_disrupted_named=
                     current["all_disrupted_named"])
        # Arrival slip and/or best-delay breach.
        slip_s = None
        if prev_best and curr_best:
            p_arr = _iso_to_epoch(prev_best.get("arrival"))
            c_arr = _iso_to_epoch(curr_best.get("arrival"))
            if p_arr is not None and c_arr is not None:
                slip_s = int(round(c_arr - p_arr))
        slip_threshold_s = thresholds[
            "arrival_slip_minutes"] * 60
        delay_threshold_s = thresholds[
            "watch_delay_minutes"] * 60
        curr_delay = (curr_best or {}).get("max_leg_delay_s")
        prev_delay = (prev_best or {}).get("max_leg_delay_s")
        slip_fires = slip_s is not None and slip_s > 0 \
            and slip_s >= slip_threshold_s
        delay_fires = curr_delay is not None \
            and curr_delay > 0 \
            and curr_delay >= delay_threshold_s \
            and (prev_delay is None
                 or prev_delay < delay_threshold_s
                 or (delay_threshold_s == 0
                     and prev_delay == 0))
        if slip_fires or delay_fires:
            emit("arrival_slipped",
                 triggers_named=[
                     name for name, fired in (
                         ("arrival_slip", slip_fires),
                         ("delay_threshold", delay_fires))
                     if fired],
                 arrival_slip_s=slip_s,
                 arrival_slip_threshold_s=slip_threshold_s,
                 previous_best_arrival=(
                     prev_best or {}).get("arrival"),
                 current_best_arrival=(
                     curr_best or {}).get("arrival"),
                 previous_best_max_leg_delay_s=prev_delay,
                 current_best_max_leg_delay_s=curr_delay,
                 watch_delay_threshold_s=delay_threshold_s,
                 delay_unknown_named=curr_delay is None)
        # Watched route/trip (plus the previous best, watched
        # implicitly) now cancelled in the pool. Absence from
        # the pool is named separately, never a cancellation.
        watched_routes = list(spec["watched_routes"])
        watched_trips = list(spec["watched_trips"])
        for route in (prev_best or {}).get("routes") or []:
            if route not in watched_routes:
                watched_routes.append(route)
        for trip in (prev_best or {}).get("trip_ids") or []:
            if trip not in watched_trips:
                watched_trips.append(trip)
        cancelled_hits = []
        for row in current["disrupted_rows"]:
            kinds = [k for k in row["reason_kinds"]
                     if k in _CANCEL_REASON_KINDS]
            if not kinds:
                continue
            route_hit = [r for r in watched_routes
                         if r.lower() in [x.lower() for x in
                                          row["routes"]]]
            trip_hit = [t for t in watched_trips
                        if t in row["trip_ids"]]
            prev_best_hit = prev_id is not None and \
                row["identity_hash"] == prev_id
            if route_hit or trip_hit or prev_best_hit:
                cancelled_hits.append({
                    "identity_hash": row["identity_hash"],
                    "label": row["label"],
                    "excluded_named": row["excluded_named"],
                    "cancel_reason_kinds": kinds,
                    "watched_routes_matched": route_hit,
                    "watched_trips_matched": trip_hit,
                    "previous_best_matched_named":
                        prev_best_hit,
                    "provenance": _watch_prov(
                        "cancelled in this poll's pool")})
        if cancelled_hits:
            emit("watched_cancelled", hits=cancelled_hits)
        # New alerts at or above the severity threshold.
        # Absent severity ranks 0 and is named, never
        # defaulted upward to fire the event.
        prev_alert_keys = {
            a.get("alert_key") for a in
            prev_snapshot.get("alerts") or []}
        threshold_rank = _SEVERITY_RANK.get(
            thresholds["alert_severity_threshold"], 2)
        fresh = [a for a in current["alerts"]
                 if a["alert_key"] not in prev_alert_keys]
        firing = [a for a in fresh
                  if _SEVERITY_RANK.get(
                      a.get("severity_level"), 0)
                  >= threshold_rank]
        new_alerts_below = len(fresh) - len(firing)
        if firing:
            emit("new_alert", alerts=firing,
                 alert_severity_threshold=thresholds[
                     "alert_severity_threshold"],
                 new_alerts_below_threshold_named=
                     new_alerts_below)
        # Recovery: previously empty/all-disrupted (or the
        # best was delay-breaching) and now a best survives.
        prev_degraded = bool(
            prev_snapshot.get("empty_named")
            or prev_snapshot.get("all_disrupted_named")
            or (prev_best is None and present)
            or (prev_delay is not None
                and delay_threshold_s > 0
                and prev_delay >= delay_threshold_s))
        if prev_degraded and curr_best and not (
                curr_delay is not None
                and delay_threshold_s > 0
                and curr_delay >= delay_threshold_s):
            emit("recovered",
                 previous_empty_named=bool(
                     prev_snapshot.get("empty_named")),
                 previous_all_disrupted_named=bool(
                     prev_snapshot.get(
                         "all_disrupted_named")),
                 previous_best_max_leg_delay_s=prev_delay,
                 current_best=curr_best)
        if not events:
            emit("no_change",
                 best_identity_hash=curr_id,
                 best_arrival=(curr_best or {}).get(
                     "arrival"),
                 best_score_s=(curr_best or {}).get(
                     "score_s"),
                 excluded_identities_unchanged_named=(
                     sorted(prev_snapshot.get(
                         "excluded_identities") or [])
                     == current["excluded_identities"]),
                 new_alerts_below_threshold_named=
                     new_alerts_below)
    # Watched presence is reported on every poll, baseline
    # included; on rung-down it is unknown, never absent.
    if current is not None:
        pool_routes = {r.lower() for row in
                       current["pool_rows"]
                       for r in row["routes"]}
        pool_trips = {t for row in current["pool_rows"]
                      for t in row["trip_ids"]}
        for kind, values, pool in (
                ("route", spec["watched_routes"],
                 pool_routes),
                ("trip", spec["watched_trips"], pool_trips)):
            for value in values:
                key = value.lower() if kind == "route" \
                    else value
                watched_status.append({
                    "kind": kind, "value": value,
                    "status": (
                        "present_in_pool" if key in pool
                        else "absent_from_pool_named"),
                    "absence_is_not_cancellation_named":
                        key not in pool,
                    "provenance": _watch_prov(
                        "watched presence in this poll's "
                        "pool; pool cap "
                        f"{MAX_ITINERARIES}")})
    elif rung_error is not None:
        for kind, values in (
                ("route", spec["watched_routes"]),
                ("trip", spec["watched_trips"])):
            for value in values:
                watched_status.append({
                    "kind": kind, "value": value,
                    "status": "unknown_rung_down_named",
                    "absence_is_not_cancellation_named":
                        True,
                    "provenance": _watch_prov(
                        "rung down; watched presence "
                        "unknown this poll")})
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_receipt",
        "spec": spec,
        "previous_hash": previous_hash,
        "snapshot": current,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": current, "event_names": event_names})
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    return {
        "ok": True, "action": "transit_reroute_watch",
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no watch state; the "
                    "caller persists receipt and passes it "
                    "as previous on the next poll. No "
                    "external send was made or is claimed"},
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_hash": previous_hash,
        "previous_snapshot_summary": (
            None if prev_snapshot is None else {
                "best": prev_snapshot.get("best"),
                "excluded_count_named": len(
                    prev_snapshot.get(
                        "excluded_identities") or []),
                "alert_count_named": len(
                    prev_snapshot.get("alerts") or []),
                "empty_named": bool(
                    prev_snapshot.get("empty_named")),
                "all_disrupted_named": bool(
                    prev_snapshot.get(
                        "all_disrupted_named")),
                "provenance": _watch_prov(
                    "caller-supplied previous, summarised")}),
        "current_snapshot": current,
        "events": events,
        "event_names": event_names,
        "change_detected": event_names not in (
            ["no_change"], ["baseline_established"]),
        "new_alerts_below_threshold_named": new_alerts_below,
        "watched_status": watched_status,
        "empty_named": bool(current
                            and current["empty_named"]),
        "all_disrupted_named": bool(
            current and current["all_disrupted_named"]),
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "current_reroute": reroute,
        "receipt": receipt,
        "coverage_note": (
            "comparison is over the itineraries MOTIS "
            "returned this poll (pool cap "
            f"{MAX_ITINERARIES}) against the caller-supplied "
            "previous snapshot; a service outside the pool "
            "is invisible, absence from the pool is not a "
            "cancellation, empty/all-disrupted/rung-down are "
            "distinct named states, and no service, alert, "
            "or delivery is invented"),
        "provenance": _prov(
            "transit_reroute_watch", now,
            note="one transit_reroute poll compared locally "
                 "against caller-owned previous state")}


def _transit_reroute_watch(origin_pt: tuple, dest_pt: tuple,
                           origin_name: str, dest_name: str,
                           spec: dict, previous: tuple,
                           fetch: Callable,
                           now: float) -> dict:
    try:
        reroute = _transit_reroute(
            origin_pt, dest_pt, origin_name, dest_name,
            spec["depart_at"], spec["modes"], spec["limit"],
            spec["disruption"], fetch, now)
    except Exception as exc:  # rung failure is a watch event
        return _watch_finish(
            spec, previous, None,
            f"transit_reroute rung failed: {exc}", now)
    return _watch_finish(spec, previous, reroute, None, now)


# Delivery seam for transit_reroute_watch events. The watch
# action itself stays receipt-only; this successor encodes a
# hash-verified watch result for an allowlisted channel and,
# only under a strict boolean authorization, hands the encoded
# envelope to a caller-injected sender callable. There is no
# built-in telegram/whatsapp/http/file sender in this organ:
# without an injected sender the proof level is ``encoded``
# and no external send is made or claimed. Proof levels are
# ordered and never upgraded: encoded (rendered + hashed
# here) != handed_off (injected sender accepted) != received
# (sender reports the far side received it) != acked (sender
# reports an acknowledgement). Dedupe state and the receipt
# chain are caller-owned, exactly like watch state; no
# scheduler, persistence, or live delivery is claimed.
DELIVERY_CHANNELS = ("telegram", "whatsapp", "http", "file")
DELIVERY_PROOF_LEVELS = ("encoded", "handed_off", "received",
                         "acked")
MAX_DELIVERY_WATCH_CHARS = 200_000
MAX_DELIVERY_EVENTS = 8
MAX_DELIVERY_ATTEMPTS = 5
MAX_DELIVERY_RETRY_BASE_S = 3600
MAX_DELIVERY_RETRY_DELAY_S = 86_400
MAX_DELIVERY_TARGET_CHARS = 500
MAX_DELIVERY_PRIOR_RECEIPTS = 20
_DELIVERY_PAYLOAD_CAPS = {"telegram": 4096, "whatsapp": 4096,
                          "http": 65_536, "file": 65_536}
_DELIVERY_SENDER_STATUSES = {
    "accepted": "handed_off", "handed_off": "handed_off",
    "received": "received", "ack": "acked",
    "acked": "acked", "acknowledged": "acked"}
_SECRET_KEY_NAMES = frozenset({
    "token", "secret", "password", "passwd", "api_key",
    "apikey", "authorization", "cookie", "access_token",
    "refresh_token", "bot_token", "private_key", "credential",
    "credentials", "session", "auth"})
_SECRET_VALUE_PATTERNS = (
    r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}",
    r"\bsk-[A-Za-z0-9_-]{16,}",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bxox[baprs]-[A-Za-z0-9-]{10,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\b\d{8,}:[A-Za-z0-9_-]{30,}\b",
    r"(?i)\b(api[_-]?key|access[_-]?token|bot[_-]?token|"
    r"token|secret|password|passwd|authorization|cookie)"
    r"\s*[:=]\s*\S+",
    r"https?://[^\s/@:]+:[^\s/@]+@",
    r"[?&](api[_-]?key|access[_-]?token|token|secret|"
    r"password)=[^&\s]+",
)


def _delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery"],
            "note": note}


def _secret_shaped(value: Any, path: str = "payload",
                   depth: int = 0) -> str | None:
    """Path of the first secret-shaped value, else None. The
    secret itself is never returned or echoed. Hash fields
    (receipt_hash, identity_hash, alert_key, dedupe keys) are
    exempt: a sha256 digest is the proof mechanism, not a
    credential."""
    if depth > 12:
        return f"{path} (nested too deep to scan named)"
    if isinstance(value, dict):
        for key, item in value.items():
            name = str(key).lower()
            if name in _SECRET_KEY_NAMES and item not in (
                    None, "", False):
                return f"{path}.{key} (secret-named field)"
            if name.endswith("_hash") or name in (
                    "alert_key", "dedupe_key",
                    "identity_hash"):
                continue
            found = _secret_shaped(
                item, f"{path}.{key}", depth + 1)
            if found:
                return found
        return None
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found = _secret_shaped(
                item, f"{path}[{index}]", depth + 1)
            if found:
                return found
        return None
    if isinstance(value, str):
        for pattern in _SECRET_VALUE_PATTERNS:
            if re.search(pattern, value):
                return f"{path} (secret-shaped value)"
    return None


def _parse_delivery_watch(watch_result: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch result, a {receipt, events} pair, or
    a bare watch receipt (events then carry names only,
    detail_absent_named), as a dict or JSON string. The
    receipt hash is verified exactly as the watch action
    verifies a previous receipt; a tampered receipt is
    refused named and nothing is encoded from it."""
    if watch_result is None or (
            isinstance(watch_result, str)
            and not watch_result.strip()):
        return None, None, _bad(
            "watch_result is required: a "
            "transit_reroute_watch result or its receipt")
    obj = watch_result
    if isinstance(watch_result, str):
        if len(watch_result) > MAX_DELIVERY_WATCH_CHARS:
            return None, None, _bad(
                "watch_result must be <= "
                f"{MAX_DELIVERY_WATCH_CHARS} chars "
                "(refused, not truncated)")
        try:
            obj = json.loads(watch_result)
        except ValueError:
            return None, None, _bad(
                "watch_result must be a JSON string carrying "
                "a transit_reroute_watch result or receipt")
    if not isinstance(obj, dict):
        return None, None, _bad(
            "watch_result must be an object or JSON string")
    if len(json.dumps(obj, default=str)) \
            > MAX_DELIVERY_WATCH_CHARS:
        return None, None, _bad(
            "watch_result must be <= "
            f"{MAX_DELIVERY_WATCH_CHARS} chars serialised "
            "(refused, not truncated)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "watch_result carries no watch receipt with a "
            "receipt_hash; delivery binds to the hash-verified "
            "receipt, never to unverified event text")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "watch receipt hash mismatch: the receipt does "
            "not bind its spec/previous/snapshot/events "
            "(tampered or mismatched receipt refused named; "
            "nothing encoded or sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names) <= MAX_DELIVERY_EVENTS) \
            or any(name not in WATCH_EVENTS
                   for name in event_names):
        return None, None, _bad(
            "watch receipt event_names must be 1.."
            f"{MAX_DELIVERY_EVENTS} names from the watch "
            "event vocabulary: " + ",".join(WATCH_EVENTS))
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance": _delivery_prov(
                       "event name from hash-verified "
                       "receipt; detail absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "watch_result events must match the receipt "
            "event_names in order (events outside the "
            "hash-bound receipt are refused named)")
    return receipt, events, None


def _parse_delivery_channels(channels: Any) -> list | dict:
    parts = _parse_csv_list("delivery_channels", channels, 40)
    if isinstance(parts, dict):
        return parts
    parts = [part.lower() for part in parts]
    if not parts:
        return _bad(
            "delivery_channels is required (no implicit "
            "channel); allowlist: "
            + ",".join(DELIVERY_CHANNELS))
    bad = [part for part in parts
           if part not in DELIVERY_CHANNELS]
    if bad:
        return _bad(
            f"unknown delivery channel(s) {bad}; allowlist: "
            + ",".join(DELIVERY_CHANNELS)
            + " (refused named, never mapped to a guess)")
    if len(parts) != len(set(parts)):
        return _bad("delivery_channels must not repeat "
                    "entries")
    return parts


def _parse_delivery_targets(targets: Any,
                            channels: list) -> dict | dict:
    """{channel: target} from a dict, a JSON string, or
    channel=target csv (JSON preferred: an http target may
    itself contain '=' or ','). Every requested channel
    needs an explicit target; targets for unrequested
    channels are refused named, never silently used."""
    obj = targets
    if isinstance(targets, str) and targets.strip():
        text = targets.strip()
        if text.startswith("{"):
            try:
                obj = json.loads(text)
            except ValueError:
                return _bad(
                    "delivery_targets JSON string is not "
                    "valid JSON")
        else:
            obj = {}
            for pair in text.split(","):
                if "=" not in pair:
                    return _bad(
                        "delivery_targets csv entries must "
                        "be channel=target")
                key, value = pair.split("=", 1)
                obj[key.strip().lower()] = value.strip()
    if not isinstance(obj, dict) or not obj:
        return _bad(
            "delivery_targets is required: an object or "
            "JSON string mapping each channel to its target")
    normalised = {}
    for key, value in obj.items():
        channel = str(key).strip().lower()
        if channel not in DELIVERY_CHANNELS:
            return _bad(
                f"delivery_targets channel {channel!r} is "
                "not in the allowlist: "
                + ",".join(DELIVERY_CHANNELS))
        if channel not in channels:
            return _bad(
                f"delivery_targets carries {channel!r} but "
                "delivery_channels does not request it "
                "(refused named, not silently used)")
        if not isinstance(value, str) or not value.strip() \
                or len(value.strip()) \
                > MAX_DELIVERY_TARGET_CHARS:
            return _bad(
                f"delivery_targets[{channel}] must be a "
                f"string of 1..{MAX_DELIVERY_TARGET_CHARS} "
                "chars")
        normalised[channel] = value.strip()
    missing = [channel for channel in channels
               if channel not in normalised]
    if missing:
        return _bad(
            "delivery_targets missing target for channel(s) "
            f"{missing} (no default target is invented)")
    for channel, target in normalised.items():
        error = _validate_delivery_target(channel, target)
        if error:
            return error
    return normalised


def _validate_delivery_target(channel: str,
                              target: str) -> dict | None:
    if channel == "telegram":
        if not re.fullmatch(
                r"(@[A-Za-z0-9_]{5,64}|-?\d{5,20})", target):
            return _bad(
                "telegram target must be @channel_name or a "
                "numeric chat id (a bot token is a secret "
                "and is refused, never a target)")
    elif channel == "whatsapp":
        if not re.fullmatch(r"\+?\d{7,15}", target):
            return _bad(
                "whatsapp target must be a phone number of "
                "7..15 digits, optional leading +")
    elif channel == "http":
        parsed = urllib.parse.urlparse(target)
        if parsed.scheme != "https" or not parsed.hostname:
            return _bad(
                "http target must be an https URL with a "
                "host (plain http delivery is refused named)")
        if parsed.username or parsed.password:
            return _bad(
                "http target must not embed credentials in "
                "the URL (secret-shaped target refused)")
        query_keys = {key.lower() for key, _value in
                      urllib.parse.parse_qsl(parsed.query)}
        if query_keys & _SECRET_KEY_NAMES:
            return _bad(
                "http target query carries a secret-named "
                "parameter (refused named; credentials "
                "belong to the injected sender, not the "
                "target)")
    elif channel == "file":
        parts = target.replace("\\", "/").split("/")
        if target.startswith(("/", "~")) or ".." in parts \
                or any(not part for part in parts) \
                or not re.fullmatch(
                    r"[A-Za-z0-9._/-]+", target):
            return _bad(
                "file target must be a relative path with "
                "no .., no leading / or ~, and plain "
                "path characters (the injected sender owns "
                "where the root is; this organ writes "
                "nothing)")
    return None


def _mask_delivery_target(channel: str, target: str) -> str:
    """Receipts and rows carry a masked target plus its hash;
    the raw target goes only to the injected sender."""
    if channel == "telegram" and target.startswith("@"):
        return target[:3] + "***"
    if channel == "whatsapp":
        return target[:3] + "***" + target[-2:]
    if channel == "http":
        parsed = urllib.parse.urlparse(target)
        return f"https://{parsed.hostname}/***"
    if channel == "file":
        return "***" + target.rsplit("/", 1)[-1][-12:]
    return "***" + target[-2:]


def _delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "best_changed":
        best = event.get("current_best") or {}
        return (f"- best_changed: now {best.get('label') or 'none'}"
                f" arriving {best.get('arrival') or 'unknown'}")
    if name == "arrival_slipped":
        return (f"- arrival_slipped: slip "
                f"{event.get('arrival_slip_s')}s, triggers "
                f"{','.join(event.get('triggers_named') or [])}, "
                f"arrival {event.get('current_best_arrival')}")
    if name == "watched_cancelled":
        labels = [str(hit.get("label"))
                  for hit in event.get("hits") or []][:5]
        return "- watched_cancelled: " + ", ".join(labels)
    if name == "new_alert":
        headers = [str(alert.get("header_text") or
                       alert.get("code") or "alert")[:160]
                   for alert in event.get("alerts") or []][:3]
        return "- new_alert: " + "; ".join(headers)
    if name == "recovered":
        best = event.get("current_best") or {}
        return (f"- recovered: best {best.get('label')} "
                f"arriving {best.get('arrival')}")
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline_established":
        return "- baseline_established: watch baseline stored"
    if name == "no_change":
        return (f"- no_change: best arrival "
                f"{event.get('best_arrival')}")
    return f"- {name}"


def _render_delivery(channel: str, receipt: dict,
                     events: list,
                     dedupe_key: str) -> str:
    """Plain-word rendering per channel. Telegram/whatsapp
    get a short human message, http a JSON envelope, file a
    headed text record. Rendering is encoding only: proof
    level encoded, nothing sent."""
    spec = receipt.get("spec") or {}
    origin = str(spec.get("origin") or "origin")[:200]
    destination = str(
        spec.get("destination") or "destination")[:200]
    lines = [_delivery_event_line(event) for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind": "transit_reroute_watch_delivery",
            "origin": origin, "destination": destination,
            "depart_at": spec.get("depart_at"),
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "watch_receipt_hash": receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = (f"Transit watch: {origin} -> {destination}")
    body = "\n".join(lines)
    footer = (f"watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"depart_at: {spec.get('depart_at')}\n"
            f"watch_receipt_hash: {receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_delivery(prior: Any) -> tuple:
    """(delivered_dedupe_keys, previous_delivery_hash,
    error). Caller-owned dedupe/chain state: a prior delivery
    result, its receipt, or a list of either (<=20), dict or
    JSON string. Each prior receipt hash is verified; a
    tampered prior is refused named rather than trusted for
    dedupe. Only rows the sender seam accepted (handed_off
    or above) count as delivered for dedupe: an encoded-only
    or nacked row must not suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return set(), None, None
    obj = prior
    if isinstance(prior, str):
        if len(prior) > MAX_DELIVERY_WATCH_CHARS:
            return set(), None, _bad(
                "prior_delivery must be <= "
                f"{MAX_DELIVERY_WATCH_CHARS} chars "
                "(refused, not truncated)")
        try:
            obj = json.loads(prior)
        except ValueError:
            return set(), None, _bad(
                "prior_delivery must be a JSON string "
                "carrying a delivery result/receipt or a "
                "list of them")
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return set(), None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: set = set()
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return set(), None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return set(), None, _bad(
                "prior_delivery entry carries no delivery "
                "receipt_hash (unverified dedupe state "
                "refused named)")
        expected = _canonical_hash({
            "watch_receipt_hash":
                receipt.get("watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return set(), None, _bad(
                "prior delivery receipt hash mismatch "
                "(tampered dedupe/chain state refused "
                "named)")
        previous_hash = receipt["receipt_hash"]
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                delivered.add(row["dedupe_key"])
        for key in receipt.get("delivered_dedupe_keys") or []:
            delivered.add(key)
    return delivered, previous_hash, None


def _transit_watch_delivery(
        watch_result: Any, authorize: Any, channels: Any,
        targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        prior_delivery: Any, sender: Callable | None,
        clock: Callable | None, now: float) -> dict[str, Any]:
    # Strict authorization: only the boolean True authorizes
    # a handoff. "true", 1, and "yes" are refused named at
    # this seam (the endpoint parses its query string into a
    # real bool before calling; a truthy accident must never
    # become a send).
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean (true/false); "
            f"got {authorize!r} (refused named, nothing "
            "encoded or sent)")
    receipt, events, error = _parse_delivery_watch(
        watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt, 1,
                   MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused named; "
            "the retry budget is not silently extended)")
    quiet = _parse_csv_list("quiet_events", quiet_events, 40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; vocabulary: "
            + ",".join(WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(WATCH_EVENTS))
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped payload refusal runs before any encoding
    # is handed anywhere, and the refusal names the path,
    # never the value.
    for label, payload in (("watch_result", receipt),
                           ("watch_events", events),
                           ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the watch "
                "payload, targets, or rendered text "
                "(nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable returning "
                        "epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return finite "
                        "epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or None")
    sender_kind = None
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    suppressed_names = [name for name in event_names
                        if name not in [event["event"]
                                        for event
                                        in deliverable]]
    deliverable_names = [event["event"]
                         for event in deliverable]
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "watch_receipt_hash": receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "provenance": _delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif dedupe_key in delivered_keys:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
        else:
            payload = _render_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload, "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload refused "
                    f"named at {found} (nothing sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["proof_level"] = "encoded"
            elif not authorize:
                row["status"] = "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error": "sender_exception_named: "
                                 f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or "").lower() \
                        not in (set(_DELIVERY_SENDER_STATUSES)
                            | {"nack", "rejected",
                               "failed"}):
                    answer = {
                        "status": "nack",
                        "error": "invalid_sender_response_"
                                 "named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    row["provider_id_named"] = str(
                        answer["provider_id"])[:120]
                if sender_status in _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    row["sender_error_named"] = str(
                        answer.get("error")
                        or "nack without error named")[:200]
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan only; "
                                    "no scheduler runs it "
                                    "and no sleep happens "
                                    "here — the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = True
                    else:
                        row["retryable_named"] = False
        # Hash-chained per-channel receipt: binds the chain
        # head, dedupe key, masked-target hash, payload hash,
        # proof level, and attempt. The next call passes this
        # result as prior_delivery to extend the chain.
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_receipt",
        "watch_receipt_hash": receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash": previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "delivery_state": delivery_state,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "watch_receipt_hash": receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_kind_named": sender_kind,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != acked; a "
            "level is claimed only from the injected "
            "sender's own answer, and even acked is the "
            "sender's report, not this organ observing the "
            "far side"),
        "watch_receipt_hash": receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(suppressed_names),
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders and "
            "hash-binds watch events and hands envelopes to "
            "a caller-injected sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender, runs no scheduler, "
            "persists no dedupe or chain state (the caller "
            "passes prior_delivery back), and claims no "
            "external or live delivery"),
        "provenance": _delivery_prov(
            "hash-verified watch receipt encoded per "
            "allowlisted channel; handoff via injected "
            "sender seam only")}



# --- Transit watch delivery audit (read-only) ---------------
# The delivery seam above hands envelopes to an injected
# sender and hash-chains ack/nack receipts; this successor is
# the auditor for that chain. It is a pure local read over
# caller-owned delivery results/receipts (plus optional
# prior_delivery chain context and an optional watch
# receipt): no sender is injected or called, no socket is
# opened, nothing is persisted, and delivery stays
# receipt_only_no_external_send. Unlike the delivery seam,
# which refuses a tampered prior/watch receipt named, the
# audit reports tampering as closed-vocabulary findings so a
# broken chain can be inspected whole instead of refused at
# the first break. The one refusal kept is secret-shaped
# input: an audit must never echo a credential into a
# finding, a digest, or a receipt, so secret-shaped payloads
# are refused named by path, never by value, before any
# finding is computed.
DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "watch_receipt_hash_missing",
    "watch_receipt_mismatch",
    "watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
)
_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "watch_receipt_mismatch",
    "watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
MAX_AUDIT_RECEIPTS = 50
MAX_AUDIT_CHARS = 1_000_000
MAX_AUDIT_COOLDOWN_S = 86_400
_AUDIT_CLAIM_FLAGS = ("external_send_claimed",
                      "live_delivery_claimed",
                      "scheduler_claimed",
                      "persistence_claimed",
                      "external_delivery_claimed")
_AUDIT_NACK_STATUSES = frozenset({"nack", "rejected",
                                  "failed"})
_AUDIT_ENCODED_ROW_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit"],
            "note": note}


def _audit_escape(value: Any, cap: int = 160) -> str:
    """Escape caller-controlled text for the plain-word
    digest and finding details: HTML metacharacters are
    entity-escaped and control characters stripped, so a
    hostile provider id, sender error, or channel name can
    never break out of the digest markup or forge a line.
    Secrets never reach here (secret-shaped input is refused
    before findings), and raw targets/payloads are never
    included in digest text at all."""
    import html
    text = str(value)[:cap]
    text = "".join(ch for ch in text
                   if ch >= " " or ch in "\t")
    return html.escape(text, quote=True)


def _parse_audit_input(name: str, value: Any) -> tuple:
    """(object_or_None, error). Dict/list passes through,
    a JSON string is parsed, empty means absent. Size is
    refused named above the cap, never truncated: an audit
    over a truncated chain would certify what it did not
    see."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None
    obj = value
    if isinstance(value, str):
        if len(value) > MAX_AUDIT_CHARS:
            return None, _bad(
                f"{name} must be <= {MAX_AUDIT_CHARS} chars "
                "(refused, not truncated)")
        try:
            obj = json.loads(value)
        except ValueError:
            return None, _bad(
                f"{name} must be a JSON string carrying "
                "delivery result(s)/receipt(s)")
    if len(json.dumps(obj, default=str)) > MAX_AUDIT_CHARS:
        return None, _bad(
            f"{name} must be <= {MAX_AUDIT_CHARS} chars "
            "serialised (refused, not truncated)")
    return obj, None


def _audit_receipt_of(item: Any) -> dict | None:
    if not isinstance(item, dict):
        return None
    receipt = item.get("receipt")
    return receipt if isinstance(receipt, dict) else item


def _delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "watch_receipt_hash":
            receipt.get("watch_receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "watch_result", watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: delivery "
            "result(s)/receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: the audit
    # reports paths, never values, and no finding, digest,
    # or receipt below may carry a credential.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical" if code in _AUDIT_CRITICAL
                    else "info" if code in _AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional watch receipt cross-binding, lenient: a
    # tampered watch receipt is a finding, not a refusal,
    # because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("watch_receipt_hash_missing",
                 detail="watch_result carries no receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("watch_receipt_hash_mismatch",
                     detail="watch receipt does not bind "
                            "spec/previous/snapshot/events")
    # Prior chain context, lenient for the same reason: its
    # delivered dedupe keys and head anchor the audited
    # chain, and its own tampering is flagged, not trusted
    # silently and not refused.
    prior_delivered: set = set()
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if _delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior delivery receipt hash "
                            "does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get(
                            "dedupe_key"):
                        prior_delivered.add(row["dedupe_key"])
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.add(key)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None,
                "transit_reroute_watch_delivery_receipt"):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        # Chain recomputation: each receipt's previous link
        # must name the prior receipt (or the prior_delivery
        # head for the first audited receipt). A first link
        # with no anchor supplied is named info, not a
        # failure: mid-chain audits are legitimate.
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get("watch_receipt_hash"):
            flag("watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "watch_receipt_hash") != watch_hash:
            flag("watch_receipt_mismatch", index,
                 detail="delivery binds a different watch "
                        "receipt than the one supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim flags: this organ never claims external or
        # live delivery, a scheduler, or persistence; a
        # receipt/result claiming any is critical, and a
        # fixture sender behind such a claim is the
        # fixture-as-live forgery named separately.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if "fixture" in sender_kind.lower():
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AUDIT_ENCODED_ROW_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "watch_receipt_hash":
                        receipt.get("watch_receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named"):
                counts["duplicate_suppressed" if status
                       .startswith("duplicate")
                       else "quiet_suppressed"] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status == "duplicate_suppressed_named" \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            # Channel receipt recomputation binds the chain
            # link, dedupe, target/payload hashes, proof,
            # status, and attempt exactly as the seam
            # issued it.
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness: every
            # nack must carry exactly one disposition — a
            # bounded retry plan, retries exhausted (the
            # dead letter, surfaced unresolved), or
            # retryable_named=False.
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if exhausted:
                    counts["dead_letters"] += 1
                    dead_letters.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "attempt": attempt,
                        "disposition_named":
                            "dead_letter_unresolved_"
                            "operator_action_required"})
                    flag("dead_letter_named_unresolved",
                         index, channel)
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                # Only sender attempts count in the attempt
                # sequence: an encoded or duplicate-
                # suppressed row reusing attempt 1 is not a
                # replay, it never reached the sender.
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                if dedupe_key in prior_delivered:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            if not event_names:
                expected_states = {
                    "suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    # Attempt sequences per dedupe key across the chain: a
    # replayed attempt number or a skipped attempt breaks
    # retry completeness even when each receipt hashes.
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    # Retry plans whose not_before has passed with no later
    # attempt for the same dedupe key are overdue: the plan
    # was receipted but nobody re-invoked, and the audit
    # names it instead of letting it age silently.
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "watch_receipt_hash": watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    # Verify a supplied prior audit receipt: its hash must
    # recompute, and when receipts are also supplied its
    # binding (audited hashes + digest) must match this
    # audit. Verification is read-only; a mismatch is a
    # critical finding, never a silent pass.
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "watch_receipt_hash":
                supplied.get("watch_receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Delivery audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; "
          "receipt-only, no external send claimed.")
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "watch_receipt_hash": watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "watch_receipt_hash": watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned delivery "
            "receipts: chain/channel/dedupe hashes are "
            "recomputed, ack/nack/partial/retry/dead-letter "
            "completeness and dedupe/cooldown violations "
            "are named from a closed vocabulary, and "
            "fixture-as-live claims are critical; no sender "
            "is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent — not that any far side received "
            "anything"),
        "provenance": _audit_prov(
            "hash-chain recomputation over caller-owned "
            "delivery receipts; receipt-only, no external "
            "send")}


# --- Transit delivery audit watch ------------------------------
# One poll of the delivery-audit surface compared against a
# caller-owned previous audit-watch receipt (or a bare prior
# audit receipt as the baseline snapshot). The organ stores
# nothing, calls no sender, opens no socket: state is the
# hash receipt the caller persists and passes back, delivery
# is receipt-only, and no external send is claimed. The
# previous receipt is hash-verified strictly (tampered state
# is refused named, never compared against); a current audit
# that cannot be derived or does not hash-verify is the
# named rung_down event, never a silent no_change.
AUDIT_WATCH_EVENTS = (
    "baseline", "no_change", "new_finding",
    "finding_resolved", "dead_letter_growth",
    "ack_rate_drop", "fixture_as_live", "recovered",
    "rung_down",
)
_AUDIT_WATCH_SEVERITIES = ("critical", "major", "info")
_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "quiet_suppressed",
    "partial_receipts", "dead_letters", "retry_pending",
    "retry_overdue",
)
MAX_AUDIT_WATCH_FINDINGS = 200
MAX_AUDIT_WATCH_COUNT = 100_000
MAX_AUDIT_WATCH_DEAD_GROWTH = 1_000
MAX_AUDIT_WATCH_LABEL = 80
_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
})


def _audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_watch"],
            "note": note}


def _audit_finding_severity(code: str) -> str:
    if code in _AUDIT_CRITICAL:
        return "critical"
    if code in _AUDIT_INFO:
        return "info"
    return "major"


def _audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "watch_receipt_hash":
            receipt.get("watch_receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified audit receipt into the comparable snapshot:
    finding codes with severities, severity/count totals,
    ack rate over handed-off rows, dead letters, fixture
    flag, chain head. Anything structurally unusable or
    inconsistent with the closed finding vocabulary is a
    named error, never repaired or defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (
            None,
            "transit_reroute_watch_delivery_audit_receipt"):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    unknown = [c for c in codes
               if c not in DELIVERY_AUDIT_FINDINGS]
    if unknown:
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        # Occurrence counts must at least cover the unique
        # codes of that severity; fewer is inconsistent.
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "watch_receipt_hash":
            receipt.get("watch_receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AUDIT_FIXTURE_CODES & set(codes)),
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _parse_previous_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch result, an audit-watch receipt, a
    whole audit result, or a bare audit receipt (baseline
    snapshot), dict or JSON string. Hash verification is
    strict: tampered caller state is refused named."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch receipt/result "
            "or an audit receipt/result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch",
        "transit_reroute_watch_delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior audit-watch receipt/result or a "
            "prior audit receipt/result"))
    kind = receipt.get("kind")
    if kind == \
            "transit_reroute_watch_delivery_audit_watch_" \
            "receipt" or "snapshot" in receipt:
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch receipt hash "
                        "mismatch: the receipt does not "
                        "bind its spec/previous/snapshot/"
                        "events (tampered or mismatched "
                        "state refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            # Rung-down receipts carry the last comparable
            # snapshot forward so recovery still compares.
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_audit_snapshot(snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_receipt", None)
    snapshot, snap_name = _audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _validate_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape is still checked named
    before any comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch snapshot must be "
                    "an object or null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous audit-watch snapshot "
                    "finding_codes outside the closed "
                    "vocabulary (refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous audit-watch snapshot counts "
                    "unusable (refused named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous audit-watch snapshot ack_rate "
                    "must be 0..1 or null (refused named)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous audit-watch snapshot verdict "
                    "outside clean|attention|invalid "
                    "(refused named)")
    return None


def _audit_watch_spec(label: Any, ack_floor: Any,
                      ack_drop: Any, dead_growth: Any,
                      severities: Any) -> tuple:
    """(spec_or_None, error). Thresholds are part of the
    hashed spec: changing a threshold is a named spec
    change on the next poll, never a silent re-baseline."""
    if label is None:
        label = ""
    if not isinstance(label, str) or \
            len(label.strip()) > MAX_AUDIT_WATCH_LABEL:
        return None, _bad(
            "audit_watch_label must be a string of "
            f"<= {MAX_AUDIT_WATCH_LABEL} chars")
    floor = _num("audit_watch_ack_rate_floor", ack_floor,
                 0, 1)
    if isinstance(floor, dict):
        return None, floor
    drop = _num("audit_watch_ack_rate_drop", ack_drop, 0, 1)
    if isinstance(drop, dict):
        return None, drop
    growth = _int("audit_watch_dead_letter_growth",
                  dead_growth, 1,
                  MAX_AUDIT_WATCH_DEAD_GROWTH)
    if isinstance(growth, dict):
        return None, growth
    if isinstance(severities, (list, tuple)):
        parts = [str(s).strip().lower()
                 for s in severities]
    elif isinstance(severities, str):
        parts = [p.strip().lower()
                 for p in severities.split(",") if p.strip()]
    else:
        parts = []
    if not parts or any(p not in _AUDIT_WATCH_SEVERITIES
                        for p in parts):
        return None, _bad(
            "audit_watch_finding_severities must be a "
            "non-empty csv subset of critical,major,info, "
            f"got {severities!r}")
    ordered = [s for s in _AUDIT_WATCH_SEVERITIES
               if s in parts]
    return {
        "label": label.strip(),
        "thresholds": {
            "ack_rate_floor": floor,
            "ack_rate_floor_disabled_named": floor == 0,
            "ack_rate_drop": drop,
            "dead_letter_growth": growth,
            "new_finding_severities": ordered,
        },
    }, None


def _transit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    # Parse every caller input first; secret-shaped input is
    # refused by path before any comparison, event, digest,
    # or receipt can carry a credential.
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("watch_result", watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or receipt "
                "a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = _transit_watch_delivery_audit(
            delivery_receipts, prior_delivery, watch_result,
            "", audit_cooldown_s, audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        # Verify-only: no poll comparison is claimed; the
        # receipt below re-binds the supplied receipt's own
        # snapshot/spec so verification can re-derive.
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            prev_fixture = bool(
                _AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AUDIT_FIXTURE_CODES & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_receipt",
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied audit-watch receipt by re-deriving:
    # its hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Delivery audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent and unchanged at "
            "threshold — never that any far side received "
            "anything, and no sender, socket, scheduler, "
            "or persistence is claimed"),
        "provenance": _audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, no "
            "external send")}



# --- Transit delivery audit-watch delivery seam --------------
# The audit watch above stays receipt-only; this successor
# encodes a hash-verified audit-watch result for an
# allowlisted channel and, only under strict boolean
# authorization, hands the envelope to a caller-injected
# sender. There is no built-in telegram/whatsapp/http/file
# sender in this organ and the HTTP endpoint injects none,
# so endpoint proof is encode-only named and a GET is a
# pure read. Proof levels are the delivery seam's and are
# never upgraded: encoded != handed_off != received !=
# acked. Dedupe/cooldown state and the receipt chain are
# caller-owned via prior_delivery; no scheduler,
# persistence, or live delivery is claimed, and a fixture
# sender is labelled fixture and never live.
MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S = 86_400
_AUDIT_WATCH_DELIVERY_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "receipt")


def _audit_watch_delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery"],
            "note": note}


def _parse_audit_watch_delivery_input(value: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch_delivery_audit_watch result or
    its bare receipt, dict or JSON string. The receipt
    hash is verified exactly as the audit watch issues it
    (spec + previous_hash + snapshot + event_names); a
    tampered receipt is refused named and nothing is
    encoded from it. Events, when supplied, must match
    the hash-bound event_names in order; a bare receipt
    carries names only, detail absent named."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None, _bad(
            "audit_watch_result is required: a "
            "transit_reroute_watch_delivery_audit_watch "
            "result or its receipt")
    obj, error = _parse_audit_input(
        "audit_watch_result", value)
    if error:
        return None, None, error
    if not isinstance(obj, dict):
        return None, None, _bad(
            "audit_watch_result must be an object or JSON "
            "string carrying an audit-watch result/receipt")
    if obj.get("action") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch"):
        return None, None, _bad(
            "audit_watch_result action must be "
            "transit_reroute_watch_delivery_audit_watch "
            "(a watch/audit/delivery result is not an "
            "audit-watch result; refused named)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "audit_watch_result carries no audit-watch "
            "receipt with a receipt_hash; delivery binds "
            "to the hash-verified receipt, never to "
            "unverified event text")
    if receipt.get("kind") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch_"
            "receipt"):
        return None, None, _bad(
            "audit_watch_result receipt kind must be "
            "transit_reroute_watch_delivery_audit_watch_"
            "receipt (refused named)")
    if receipt.get("receipt_version") not in (None, 1):
        return None, None, _bad(
            "audit_watch_result receipt_version "
            "unsupported (refused named)")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "audit-watch receipt hash mismatch: the "
            "receipt does not bind its spec/previous/"
            "snapshot/events (tampered or mismatched "
            "receipt refused named; nothing encoded or "
            "sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names)
            <= len(AUDIT_WATCH_EVENTS)) or any(
            name not in AUDIT_WATCH_EVENTS
            for name in event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must be 1.."
            f"{len(AUDIT_WATCH_EVENTS)} names from the "
            "audit-watch event vocabulary: "
            + ",".join(AUDIT_WATCH_EVENTS)
            + " (a verify-only receipt with no events "
            "has nothing to deliver, refused named)")
    if len(set(event_names)) != len(event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must not "
            "repeat entries (refused named)")
    snapshot = receipt.get("snapshot")
    if isinstance(snapshot, dict) and not snapshot.get(
            "rung_down_named"):
        snap_error = _validate_audit_snapshot(snapshot)
        if snap_error:
            return None, None, snap_error
    elif snapshot is not None and not isinstance(
            snapshot, dict):
        return None, None, _bad(
            "audit-watch receipt snapshot must be an "
            "object or null (refused named)")
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance":
                       _audit_watch_delivery_prov(
                           "event name from hash-verified "
                           "audit-watch receipt; detail "
                           "absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "audit_watch_result events must match the "
            "receipt event_names in order (events "
            "outside the hash-bound receipt are refused "
            "named)")
    return receipt, events, None


def _audit_watch_delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "new_finding":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- new_finding: {codes}"
    if name == "finding_resolved":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- finding_resolved: {codes}"
    if name == "dead_letter_growth":
        return ("- dead_letter_growth: "
                f"{event.get('previous_dead_letters')}"
                f" -> {event.get('current_dead_letters')}"
                f" (delta {event.get('dead_letter_delta')})")
    if name == "ack_rate_drop":
        return ("- ack_rate_drop: "
                f"{event.get('previous_ack_rate')} -> "
                f"{event.get('current_ack_rate')} "
                "triggers "
                + ",".join(event.get("triggers_named")
                           or []))
    if name == "fixture_as_live":
        return ("- fixture_as_live: fixture/external "
                "claim flags present; never treated as "
                "live delivery")
    if name == "recovered":
        reasons = ",".join(
            event.get("reasons_named") or []) or \
            str(event.get("detail") or "")[:160]
        return f"- recovered: {reasons}"
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline":
        return ("- baseline: audit-watch baseline "
                f"verdict {event.get('current_verdict')}")
    if name == "no_change":
        return ("- no_change: verdict "
                f"{event.get('current_verdict')}")
    return f"- {name}"


def _render_audit_watch_delivery(
        channel: str, receipt: dict, events: list,
        dedupe_key: str) -> str:
    """Plain-word rendering per channel, encoding only:
    proof level encoded, nothing sent. Caller-controlled
    text (spec label, finding codes, rung error) is
    escaped so it cannot forge lines or markup."""
    spec = receipt.get("spec") or {}
    label = _audit_escape(spec.get("label") or
                          "delivery audit watch", 80)
    snapshot = receipt.get("snapshot") or {}
    if snapshot.get("rung_down_named"):
        snapshot = snapshot.get("carried_snapshot") or {}
    verdict = _audit_escape(
        snapshot.get("verdict") or "unknown", 40)
    lines = [_audit_escape(
        _audit_watch_delivery_event_line(event), 400)
        for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery",
            "label": label, "verdict": verdict,
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "finding_codes":
                snapshot.get("finding_codes") or [],
            "dead_letters": snapshot.get("dead_letters"),
            "ack_rate": snapshot.get("ack_rate"),
            "audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = f"Delivery audit watch: {label} ({verdict})"
    body = "\n".join(lines)
    footer = (f"audit-watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"audit_watch_receipt_hash: "
            f"{receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_audit_watch_delivery(prior: Any) -> tuple:
    """({dedupe_key: issued_at_epoch_or_None},
    previous_delivery_hash, error). Caller-owned dedupe/
    cooldown/chain state for this seam only: a prior
    audit-watch-delivery result, its receipt, or a list
    of either (<=20), dict or JSON string. Each prior
    receipt hash is verified; a tampered prior, or a
    receipt from another seam (watch delivery, audit,
    audit watch), is refused named rather than trusted
    for dedupe. Only rows the sender seam accepted
    (handed_off or above) count as delivered: an
    encoded-only, suppressed, or nacked row must not
    suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return {}, None, None
    obj, error = _parse_audit_input("prior_delivery", prior)
    if error:
        return {}, None, error
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return {}, None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: dict = {}
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return {}, None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return {}, None, _bad(
                "prior_delivery entry carries no "
                "audit-watch-delivery receipt_hash "
                "(unverified dedupe state refused named)")
        if receipt.get("kind") not in (
                None, _AUDIT_WATCH_DELIVERY_KIND):
            return {}, None, _bad(
                "prior_delivery receipt kind must be "
                + _AUDIT_WATCH_DELIVERY_KIND
                + " (a receipt from another seam does "
                "not dedupe this one; refused named)")
        expected = _canonical_hash({
            "audit_watch_receipt_hash":
                receipt.get("audit_watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return {}, None, _bad(
                "prior audit-watch-delivery receipt hash "
                "mismatch (tampered dedupe/cooldown/"
                "chain state refused named)")
        previous_hash = receipt["receipt_hash"]
        issued = receipt.get("issued_at_epoch")
        if isinstance(issued, bool) or not isinstance(
                issued, (int, float)) or not math.isfinite(
                issued):
            issued = None
        keys = list(receipt.get("delivered_dedupe_keys")
                    or [])
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                keys.append(row["dedupe_key"])
        for key in keys:
            if isinstance(key, str) and (
                    key not in delivered
                    or (issued is not None and (
                        delivered[key] is None
                        or issued > delivered[key]))):
                delivered[key] = issued
    return delivered, previous_hash, None


def _transit_watch_delivery_audit_watch_delivery(
        audit_watch_result: Any, authorize: Any,
        channels: Any, targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        delivery_cooldown_s: Any, prior_delivery: Any,
        sender: Callable | None, clock: Callable | None,
        now: float) -> dict[str, Any]:
    # Strict authorization, exactly as the watch delivery
    # seam: only boolean True authorizes a handoff.
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean "
            f"(true/false); got {authorize!r} (refused "
            "named, nothing encoded or sent)")
    receipt, events, error = \
        _parse_audit_watch_delivery_input(
            audit_watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(
        targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt,
                   1, MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused "
            "named; the retry budget is not silently "
            "extended)")
    cooldown_s = _int(
        "delivery_cooldown_s", delivery_cooldown_s, 0,
        MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S)
    if isinstance(cooldown_s, dict):
        return cooldown_s
    quiet = _parse_csv_list("quiet_events", quiet_events,
                            40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in AUDIT_WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; "
            "vocabulary: " + ",".join(AUDIT_WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in AUDIT_WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(AUDIT_WATCH_EVENTS))
    # The shared default quiet set is no_change; for the
    # audit watch a baseline is also not an alert, so the
    # default expands to baseline+no_change, named --
    # unless the caller explicitly selected baseline in
    # deliver_events, which is an explicit override.
    default_quiet_expanded = (
        quiet == ["no_change"]
        and "baseline" not in selected)
    if default_quiet_expanded:
        quiet = ["baseline", "no_change"]
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_audit_watch_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped refusal before any encoding is handed
    # anywhere; the refusal names the path, never value.
    for label, payload in (
            ("audit_watch_result", receipt),
            ("audit_watch_events", events),
            ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the "
                "audit-watch payload, targets, or "
                "rendered text (nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable "
                        "returning epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return "
                        "finite epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or "
                    "None")
    sender_kind = None
    fixture_sender = False
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
        if _secret_shaped(sender_kind, "sender_kind"):
            sender_kind = "injected_sender_redacted_named"
        fixture_sender = "fixture" in sender_kind.lower()
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    deliverable_names = [event["event"]
                         for event in deliverable]
    suppressed_names = [name for name in event_names
                        if name not in deliverable_names]
    fixture_as_live = "fixture_as_live" in event_names
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "dead_letter_named": False,
            "fixture_sender_named": fixture_sender,
            "provenance": _audit_watch_delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        prior_issued = delivered_keys.get(dedupe_key)
        already = dedupe_key in delivered_keys
        redelivery = bool(
            already and cooldown_s > 0
            and prior_issued is not None
            and clock_now - prior_issued >= cooldown_s)
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = \
                suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif already and not redelivery and \
                cooldown_s > 0 and prior_issued is not None:
            row["status"] = "cooldown_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_s_named"] = cooldown_s
            row["prior_issued_at_epoch_named"] = \
                prior_issued
            row["retry_after_epoch"] = \
                prior_issued + cooldown_s
            row["prior_issued_in_future_named"] = \
                prior_issued > clock_now
        elif already and not redelivery:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_disabled_named"] = \
                cooldown_s == 0
            row["prior_issued_at_epoch_named"] = \
                prior_issued
        else:
            if redelivery:
                row["redelivery_after_cooldown_named"] = \
                    True
                row["cooldown_s_named"] = cooldown_s
                row["prior_issued_at_epoch_named"] = \
                    prior_issued
            payload = _render_audit_watch_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload,
                                   "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload "
                    f"refused named at {found} (nothing "
                    "sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["dead_letter_named"] = True
                row["dead_letter_reason_named"] = \
                    "payload_too_large_named"
            elif not authorize:
                row["status"] = \
                    "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "audit_watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error":
                            "sender_exception_named: "
                            f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or ""
                        ).lower() not in (
                        set(_DELIVERY_SENDER_STATUSES)
                        | {"nack", "rejected", "failed"}):
                    answer = {
                        "status": "nack",
                        "error":
                            "invalid_sender_response_named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    provider_id = str(
                        answer["provider_id"])[:120]
                    row["provider_id_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            provider_id, "provider_id")
                        else provider_id)
                if sender_status in \
                        _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = \
                        f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    sender_error = str(
                        answer.get("error")
                        or "nack without error named"
                        )[:200]
                    row["sender_error_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            sender_error, "sender_error")
                        else sender_error)
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and \
                            attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan "
                                    "only; no scheduler "
                                    "runs it and no "
                                    "sleep happens here "
                                    "— the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = \
                            True
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "retries_exhausted_named"
                    else:
                        row["retryable_named"] = False
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "non_retryable_nack_named"
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    dead = [row for row in rows if row["dead_letter_named"]]
    suppressed_rows = [row for row in rows if row[
        "status"] in ("suppressed_quiet_named",
                      "duplicate_suppressed_named",
                      "cooldown_suppressed_named")]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif dead and len(dead) == len(rows):
        delivery_state = "dead_letter_named"
    elif suppressed_rows and len(suppressed_rows) == \
            len(rows):
        delivery_state = (
            "cooldown_suppressed_named" if any(
                row["status"]
                == "cooldown_suppressed_named"
                for row in rows)
            else "duplicate_suppressed_named")
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = \
            "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": _AUDIT_WATCH_DELIVERY_KIND,
        "audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash":
            previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "delivery_state": delivery_state,
        "cooldown_s": cooldown_s,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "dead_letter_named": bool(dead),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_kind_named": sender_kind,
        "fixture_sender_labelled_named":
            fixture_sender,
        "fixture_never_live_named": bool(
            fixture_sender or fixture_as_live),
        "fixture_as_live_named": fixture_as_live,
        "built_in_sender_named": False,
        "encode_only_without_injected_sender_named":
            sender is None,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != "
            "acked; a level is claimed only from the "
            "injected sender's own answer, and even "
            "acked is the sender's report, not this "
            "organ observing the far side; a fixture "
            "sender's ack is labelled fixture and is "
            "never live delivery"),
        "audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(
            suppressed_names),
        "quiet_events_named": quiet,
        "default_quiet_expanded_named":
            default_quiet_expanded,
        "cooldown_s_named": cooldown_s,
        "cooldown_disabled_named": cooldown_s == 0,
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders "
            "and hash-binds audit-watch events and "
            "hands envelopes to a caller-injected "
            "sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender (the HTTP "
            "endpoint injects none, so endpoint proof "
            "is encode-only named and GET is a pure "
            "read), runs no scheduler, persists no "
            "dedupe/cooldown/chain state (the caller "
            "passes prior_delivery back), and claims "
            "no external or live delivery"),
        "provenance": _audit_watch_delivery_prov(
            "hash-verified audit-watch receipt encoded "
            "per allowlisted channel; handoff via "
            "injected sender seam only")}



# --- Transit audit-watch delivery audit ------------------------
# Read-only audit over caller-owned audit-watch delivery
# results/receipts (the PR #149 seam): delivery, channel, and
# dedupe hash recomputation exactly as that seam issued them,
# ack/nack/partial/retry/dead-letter completeness,
# dedupe/cooldown violations, fixture-as-live critical,
# secret-echo refusal, closed finding vocabulary, hash
# receipt + verify, escaped digest. No sender is called, no
# socket opened, nothing persisted: MEM_READ, and the HTTP
# endpoint shape is a pure read. Even a clean verdict proves
# only internal consistency of caller-owned receipts under
# unkeyed sha256 -- not authenticity, not far-side receipt,
# and never that the underlying audit findings are fixed.
AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_hash_missing",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "built_in_sender_claimed",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "dead_letter_flag_mismatch",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "cooldown_row_mismatch",
    "redelivery_not_justified",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_labelling_mismatch",
    "fixture_as_live_not_named",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
)
_AWD_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "built_in_sender_claimed",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_as_live_not_named",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AWD_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
_AWD_AUDIT_ENCODED_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "cooldown_suppressed_named", "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _awd_audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit"],
            "note": note}


def _awd_delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audit_watch_receipt_hash":
            receipt.get("audit_watch_receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        audit_watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "audit_watch_result", audit_watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: audit-watch "
            "delivery result(s)/receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: paths only,
    # never values, in findings, digest, or receipt.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("audit_watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical"
                    if code in _AWD_AUDIT_CRITICAL
                    else "info" if code in _AWD_AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional audit-watch receipt cross-binding, lenient: a
    # tampered audit-watch receipt is a finding, not a
    # refusal, because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("audit_watch_receipt_hash_missing",
                 detail="audit_watch_result carries no "
                        "receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("audit_watch_receipt_hash_mismatch",
                     detail="audit-watch receipt does not "
                            "bind spec/previous/snapshot/"
                            "events")
    # Prior chain context for this seam only, lenient: its
    # delivered dedupe keys and head anchor the audited
    # chain; foreign-seam or tampered priors are flagged,
    # never trusted silently.
    prior_delivered: dict[str, Any] = {}
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if prior_receipt.get("kind") not in (
                    None, _AUDIT_WATCH_DELIVERY_KIND):
                flag("prior_receipt_kind_mismatch",
                     detail="prior receipt is from another "
                            "seam and does not dedupe this one")
            if _awd_delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior audit-watch delivery "
                            "receipt hash does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            issued_prior = prior_receipt.get("issued_at_epoch")
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get("dedupe_key"):
                        prior_delivered[row["dedupe_key"]] = \
                            issued_prior
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.setdefault(key, issued_prior)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "cooldown_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0, "fixture_receipts": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _awd_delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from audit-watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None, _AUDIT_WATCH_DELIVERY_KIND):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get("audit_watch_receipt_hash"):
            flag("audit_watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "audit_watch_receipt_hash") != watch_hash:
            flag("audit_watch_receipt_mismatch", index,
                 detail="delivery binds a different "
                        "audit-watch receipt than supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in AUDIT_WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim and fixture labelling: this organ never
        # claims external or live delivery, a scheduler,
        # persistence, or a built-in sender; a fixture
        # sender behind such a claim is fixture-as-live.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        fixture_sender = "fixture" in sender_kind.lower() \
            or item.get("fixture_sender_labelled_named") \
            is True
        if fixture_sender:
            counts["fixture_receipts"] += 1
            if item.get("fixture_sender_labelled_named") \
                    is not True or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_labelling_mismatch", index,
                     detail="fixture sender not labelled "
                            "fixture/never-live")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if fixture_sender:
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim; fixture is "
                            "never live")
        if item.get("built_in_sender_named") is True:
            flag("built_in_sender_claimed", index,
                 detail="seam has no built-in sender")
        if "fixture_as_live" in event_names and rows_present:
            if item.get("fixture_as_live_named") is not True \
                    or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_as_live_not_named", index,
                     detail="fixture_as_live event delivered "
                            "without never-live naming")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        dead_channels: list = []
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AWD_AUDIT_ENCODED_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "audit_watch_receipt_hash":
                        receipt.get(
                            "audit_watch_receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named",
                          "cooldown_suppressed_named"):
                counts[{"duplicate_suppressed_named":
                        "duplicate_suppressed",
                        "cooldown_suppressed_named":
                        "cooldown_suppressed"}.get(
                            status, "quiet_suppressed")] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status in ("duplicate_suppressed_named",
                              "cooldown_suppressed_named") \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
                if status == "cooldown_suppressed_named":
                    prior_issued = row.get(
                        "prior_issued_at_epoch_named")
                    cooldown_named = row.get("cooldown_s_named")
                    retry_after = row.get("retry_after_epoch")
                    if not isinstance(
                            prior_issued, (int, float)) \
                            or not isinstance(
                                cooldown_named, (int, float)) \
                            or not isinstance(
                                retry_after, (int, float)) \
                            or abs(retry_after - (
                                prior_issued
                                + cooldown_named)) > 1:
                        flag("cooldown_row_mismatch", index,
                             channel,
                             "retry_after != prior_issued "
                             "+ cooldown")
            if row.get("redelivery_after_cooldown_named") \
                    is True:
                prior_issued = row.get(
                    "prior_issued_at_epoch_named")
                cooldown_named = row.get("cooldown_s_named")
                if dedupe_key not in prior_delivered \
                        or not isinstance(
                            prior_issued, (int, float)) \
                        or not isinstance(
                            cooldown_named, (int, float)) \
                        or issued is None \
                        or issued - prior_issued \
                        < cooldown_named:
                    flag("redelivery_not_justified", index,
                         channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness.
            row_dead = row.get("dead_letter_named") is True
            if status == "payload_too_large_named" \
                    and not row_dead:
                flag("dead_letter_flag_mismatch", index,
                     channel,
                     "over-cap payload not dead-lettered")
            if row_dead:
                dead_channels.append(channel)
                counts["dead_letters"] += 1
                dead_letters.append({
                    "receipt_index": index,
                    "channel": _audit_escape(channel, 40),
                    "dedupe_key": dedupe_key,
                    "attempt": attempt,
                    "reason_named": _audit_escape(
                        row.get("dead_letter_reason_named")
                        or "dead_letter_named"),
                    "disposition_named":
                        "dead_letter_unresolved_"
                        "operator_action_required"})
                flag("dead_letter_named_unresolved",
                     index, channel)
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if (exhausted or row.get(
                        "retryable_named") is False) \
                        and not row_dead:
                    flag("dead_letter_flag_mismatch", index,
                         channel,
                         "terminal nack not dead-lettered")
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                redelivery = row.get(
                    "redelivery_after_cooldown_named") is True
                if dedupe_key in prior_delivered \
                        and not redelivery:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe \
                        and not redelivery:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            if sorted(receipt.get(
                    "dead_letter_channel_names") or []) \
                    != sorted(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="receipt dead-letter channels "
                            "do not match rows")
            if item.get("dead_letter_named") is not None \
                    and bool(item.get("dead_letter_named")) \
                    != bool(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="result dead-letter flag does "
                            "not match rows")
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            suppressed_rows = [
                row for row in rows
                if isinstance(row, dict) and row.get(
                    "status") in (
                    "suppressed_quiet_named",
                    "duplicate_suppressed_named",
                    "cooldown_suppressed_named")]
            if not event_names:
                expected_states = {"suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif dead_channels and len(dead_channels) \
                    == len(rows):
                expected_states = {"dead_letter_named"}
            elif suppressed_rows and len(suppressed_rows) \
                    == len(rows):
                expected_states = {
                    "cooldown_suppressed_named",
                    "duplicate_suppressed_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_receipt_hash": watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "audit_watch_receipt_hash":
                supplied.get("audit_watch_receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Audit-watch delivery audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']} "
        f"partial={counts['partial_receipts']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; ack is not "
          "fixed; fixture is never live; receipt-only, "
          "no external send claimed.", 800)
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_receipt_hash": watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_receipt_hash": watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned audit-watch "
            "delivery receipts: chain/channel/dedupe hashes "
            "are recomputed exactly as the delivery seam "
            "issued them, ack/nack/partial/retry/"
            "dead-letter completeness and dedupe/cooldown "
            "violations are named from a closed vocabulary, "
            "and fixture-as-live claims are critical; no "
            "sender is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent under unkeyed sha256 -- not "
            "authenticity, not that any far side received "
            "anything, and never that the underlying "
            "audit findings are fixed"),
        "provenance": _awd_audit_prov(
            "hash-chain recomputation over caller-owned "
            "audit-watch delivery receipts; receipt-only, "
            "no external send")}



# --- Transit audit-watch delivery audit watch ----------------
# The audit above audits one caller-owned audit-watch
# delivery chain; this successor watches that audit across
# polls, in the shape the delivery audit watch established:
# sealed hashed thresholds, caller-owned previous receipt
# hash-verified strict, nine named events over finding-code
# and count deltas, current audit supplied or derived by
# re-running the audit, verify re-derives, receipt-only
# delivery. MEM_READ pure read: no sender parameter is
# consulted, no socket opened, nothing persisted, no
# scheduler or external send claimed, and the endpoint GET
# is pure-read by construction. A fixture sender claimed
# live is critical every poll while present and never
# counted as live delivery; an ack never means the
# underlying audit findings are fixed.
AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS = AUDIT_WATCH_EVENTS
_AWD_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "cooldown_suppressed",
    "quiet_suppressed", "partial_receipts", "dead_letters",
    "retry_pending", "retry_overdue", "fixture_receipts",
)
_AWD_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
    "fixture_as_live_not_named",
})
_AWD_AUDIT_WATCH_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_receipt")
_AWD_AUDIT_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_receipt")


def _awd_audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch"],
            "note": note}


def _awd_audit_finding_severity(code: str) -> str:
    if code in _AWD_AUDIT_CRITICAL:
        return "critical"
    if code in _AWD_AUDIT_INFO:
        return "info"
    return "major"


def _awd_audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_receipt_hash":
            receipt.get("audit_watch_receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _awd_audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified audit-watch delivery audit receipt into
    the comparable snapshot: finding codes with severities,
    severity/count totals, ack rate over handed-off rows,
    dead letters, fixture flag, chain head. Anything
    structurally unusable or inconsistent with the closed
    finding vocabulary is a named error, never repaired or
    defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (None, _AWD_AUDIT_KIND):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _awd_audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    if any(c not in AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
           for c in codes):
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _awd_audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AWD_AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_receipt_hash":
            receipt.get("audit_watch_receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AWD_AUDIT_FIXTURE_CODES & set(codes)),
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _validate_awd_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape and internal
    consistency are still checked named before any
    comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch delivery audit "
                    "watch snapshot must be an object or "
                    "null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous snapshot finding_codes "
                    "outside the closed vocabulary "
                    "(refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AWD_AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous snapshot counts unusable "
                    "(refused named)")
    if snapshot.get("dead_letters") != \
            counts.get("dead_letters", 0):
        return _bad("previous snapshot dead_letters "
                    "inconsistent with counts (refused "
                    "named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous snapshot ack_rate must be "
                    "0..1 or null (refused named)")
    denominator = counts.get("acked", 0) + \
        counts.get("received", 0) + \
        counts.get("handed_off", 0)
    expected_rate = (
        round(counts.get("acked", 0) / denominator, 6)
        if denominator else None)
    if rate != expected_rate:
        return _bad("previous snapshot ack_rate "
                    "inconsistent with counts (refused "
                    "named)")
    if snapshot.get("fixture_as_live_named") is not bool(
            _AWD_AUDIT_FIXTURE_CODES & set(codes)):
        return _bad("previous snapshot fixture flag "
                    "inconsistent with finding codes "
                    "(refused named)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous snapshot verdict outside "
                    "clean|attention|invalid (refused "
                    "named)")
    return None


def _parse_previous_awd_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch delivery audit watch result/receipt,
    or a whole audit-watch delivery audit result / bare
    audit receipt (baseline snapshot), dict or JSON string.
    Hash verification is strict: tampered caller state is
    refused named, never compared unverified."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch delivery audit "
            "watch receipt/result or an audit receipt/"
            "result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch",
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior watch receipt/result or a prior "
            "audit receipt/result"))
    kind = receipt.get("kind")
    if kind == _AWD_AUDIT_WATCH_KIND or (
            "snapshot" in receipt
            and kind != _AWD_AUDIT_KIND):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch delivery "
                        "audit watch receipt hash mismatch: "
                        "the receipt does not bind its "
                        "spec/previous/snapshot/events "
                        "(tampered or mismatched state "
                        "refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_awd_audit_snapshot(
                snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_delivery_audit_watch_receipt",
                None)
    snapshot, snap_name = _awd_audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _transit_watch_delivery_audit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, audit_watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    # Secret-shaped input is refused by path before any
    # comparison, event, digest, or receipt can carry a
    # credential; the value is never echoed.
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("audit_watch_result", audit_watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or "
                "receipt a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_awd_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _awd_audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit_" \
                "watch_delivery_audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = \
            _transit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                audit_watch_result, "", audit_cooldown_s,
                audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _awd_audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in \
            AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _awd_audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWD_AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live "
                            "delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            prev_fixture = bool(
                _AWD_AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWD_AUDIT_FIXTURE_CODES
                         & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": _AWD_AUDIT_WATCH_KIND,
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied watch receipt by re-deriving: its
    # hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Audit-watch delivery audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(
            AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent under unkeyed "
            "sha256 and unchanged at threshold — never "
            "authenticity, never that any far side "
            "received anything, never that the underlying "
            "audit findings are fixed, and no sender, "
            "socket, scheduler, or persistence is "
            "claimed"),
        "provenance": _awd_audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, MEM_READ, "
            "no external send")}



# --- Transit audit-watch delivery audit watch delivery seam --
# The audit-watch delivery audit watch above (PR #172)
# stays receipt-only; this successor encodes its
# hash-verified result for an
# allowlisted channel and, only under strict boolean
# authorization, hands the envelope to a caller-injected
# sender. There is no built-in telegram/whatsapp/http/file
# sender in this organ and the HTTP endpoint injects none,
# so endpoint proof is encode-only named and a GET is a
# pure read. Proof levels are the delivery seam's and are
# never upgraded: encoded != handed_off != received !=
# acked. Dedupe/cooldown state and the receipt chain are
# caller-owned via prior_delivery; no scheduler,
# persistence, or live delivery is claimed, and a fixture
# sender is labelled fixture and never live.
MAX_AWDAW_DELIVERY_COOLDOWN_S = \
    MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S
_AWDAW_DELIVERY_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_receipt")


def _awdaw_delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery"],
            "note": note}


def _parse_awdaw_delivery_input(value: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch_delivery_audit_watch_
    delivery_audit_watch result or
    its bare receipt, dict or JSON string. The receipt
    hash is verified exactly as the audit watch issues it
    (spec + previous_hash + snapshot + event_names); a
    tampered receipt is refused named and nothing is
    encoded from it. Events, when supplied, must match
    the hash-bound event_names in order; a bare receipt
    carries names only, detail absent named."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None, _bad(
            "audit_watch_result is required: a "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch result or its receipt")
    obj, error = _parse_audit_input(
        "audit_watch_result", value)
    if error:
        return None, None, error
    if not isinstance(obj, dict):
        return None, None, _bad(
            "audit_watch_result must be an object or JSON "
            "string carrying an audit-watch result/receipt")
    if obj.get("action") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch"):
        return None, None, _bad(
            "audit_watch_result action must be "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch (an earlier watch/audit/"
            "delivery result is not this audit-watch "
            "result; refused named)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "audit_watch_result carries no audit-watch "
            "receipt with a receipt_hash; delivery binds "
            "to the hash-verified receipt, never to "
            "unverified event text")
    if receipt.get("kind") not in (
            None, _AWD_AUDIT_WATCH_KIND):
        return None, None, _bad(
            "audit_watch_result receipt kind must be "
            + _AWD_AUDIT_WATCH_KIND + " (refused named)")
    if receipt.get("receipt_version") not in (None, 1):
        return None, None, _bad(
            "audit_watch_result receipt_version "
            "unsupported (refused named)")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "audit-watch receipt hash mismatch: the "
            "receipt does not bind its spec/previous/"
            "snapshot/events (tampered or mismatched "
            "receipt refused named; nothing encoded or "
            "sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names)
            <= len(AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS)) or any(
            name not in AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
            for name in event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must be 1.."
            f"{len(AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS)} names from the "
            "audit-watch event vocabulary: "
            + ",".join(AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS)
            + " (a verify-only receipt with no events "
            "has nothing to deliver, refused named)")
    if len(set(event_names)) != len(event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must not "
            "repeat entries (refused named)")
    snapshot = receipt.get("snapshot")
    if isinstance(snapshot, dict) and not snapshot.get(
            "rung_down_named"):
        snap_error = _validate_awd_audit_snapshot(snapshot)
        if snap_error:
            return None, None, snap_error
    elif snapshot is not None and not isinstance(
            snapshot, dict):
        return None, None, _bad(
            "audit-watch receipt snapshot must be an "
            "object or null (refused named)")
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance":
                       _awdaw_delivery_prov(
                           "event name from hash-verified "
                           "audit-watch receipt; detail "
                           "absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "audit_watch_result events must match the "
            "receipt event_names in order (events "
            "outside the hash-bound receipt are refused "
            "named)")
    return receipt, events, None


def _awdaw_delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "new_finding":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- new_finding: {codes}"
    if name == "finding_resolved":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- finding_resolved: {codes}"
    if name == "dead_letter_growth":
        return ("- dead_letter_growth: "
                f"{event.get('previous_dead_letters')}"
                f" -> {event.get('current_dead_letters')}"
                f" (delta {event.get('dead_letter_delta')})")
    if name == "ack_rate_drop":
        return ("- ack_rate_drop: "
                f"{event.get('previous_ack_rate')} -> "
                f"{event.get('current_ack_rate')} "
                "triggers "
                + ",".join(event.get("triggers_named")
                           or []))
    if name == "fixture_as_live":
        return ("- fixture_as_live: fixture/external "
                "claim flags present; never treated as "
                "live delivery")
    if name == "recovered":
        reasons = ",".join(
            event.get("reasons_named") or []) or \
            str(event.get("detail") or "")[:160]
        return f"- recovered: {reasons}"
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline":
        return ("- baseline: audit-watch baseline "
                f"verdict {event.get('current_verdict')}")
    if name == "no_change":
        return ("- no_change: verdict "
                f"{event.get('current_verdict')}")
    return f"- {name}"


def _render_awdaw_delivery(
        channel: str, receipt: dict, events: list,
        dedupe_key: str) -> str:
    """Plain-word rendering per channel, encoding only:
    proof level encoded, nothing sent. Caller-controlled
    text (spec label, finding codes, rung error) is
    escaped so it cannot forge lines or markup."""
    spec = receipt.get("spec") or {}
    label = _audit_escape(spec.get("label") or
                          "delivery audit watch delivery "
                          "audit watch", 80)
    snapshot = receipt.get("snapshot") or {}
    if snapshot.get("rung_down_named"):
        snapshot = snapshot.get("carried_snapshot") or {}
    verdict = _audit_escape(
        snapshot.get("verdict") or "unknown", 40)
    lines = [_audit_escape(
        _awdaw_delivery_event_line(event), 400)
        for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery",
            "label": label, "verdict": verdict,
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "finding_codes":
                snapshot.get("finding_codes") or [],
            "dead_letters": snapshot.get("dead_letters"),
            "ack_rate": snapshot.get("ack_rate"),
            "audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = (f"Delivery audit watch delivery audit "
             f"watch: {label} ({verdict})")
    body = "\n".join(lines)
    footer = (f"audit-watch delivery audit-watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"audit_watch_delivery_audit_watch_receipt_hash: "
            f"{receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_awdaw_delivery(prior: Any) -> tuple:
    """({dedupe_key: issued_at_epoch_or_None},
    previous_delivery_hash, error). Caller-owned dedupe/
    cooldown/chain state for this seam only: a prior
    audit-watch-delivery result, its receipt, or a list
    of either (<=20), dict or JSON string. Each prior
    receipt hash is verified; a tampered prior, or a
    receipt from another seam (watch delivery, audit,
    audit watch), is refused named rather than trusted
    for dedupe. Only rows the sender seam accepted
    (handed_off or above) count as delivered: an
    encoded-only, suppressed, or nacked row must not
    suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return {}, None, None
    obj, error = _parse_audit_input("prior_delivery", prior)
    if error:
        return {}, None, error
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return {}, None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: dict = {}
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return {}, None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return {}, None, _bad(
                "prior_delivery entry carries no "
                "audit-watch-delivery receipt_hash "
                "(unverified dedupe state refused named)")
        if receipt.get("kind") not in (
                None, _AWDAW_DELIVERY_KIND):
            return {}, None, _bad(
                "prior_delivery receipt kind must be "
                + _AWDAW_DELIVERY_KIND
                + " (a receipt from another seam does "
                "not dedupe this one; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_receipt_hash":
                receipt.get("audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return {}, None, _bad(
                "prior audit-watch-delivery receipt hash "
                "mismatch (tampered dedupe/cooldown/"
                "chain state refused named)")
        previous_hash = receipt["receipt_hash"]
        issued = receipt.get("issued_at_epoch")
        if isinstance(issued, bool) or not isinstance(
                issued, (int, float)) or not math.isfinite(
                issued):
            issued = None
        keys = list(receipt.get("delivered_dedupe_keys")
                    or [])
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                keys.append(row["dedupe_key"])
        for key in keys:
            if isinstance(key, str) and (
                    key not in delivered
                    or (issued is not None and (
                        delivered[key] is None
                        or issued > delivered[key]))):
                delivered[key] = issued
    return delivered, previous_hash, None


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        audit_watch_result: Any, authorize: Any,
        channels: Any, targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        delivery_cooldown_s: Any, prior_delivery: Any,
        sender: Callable | None, clock: Callable | None,
        now: float) -> dict[str, Any]:
    # Strict authorization, exactly as the watch delivery
    # seam: only boolean True authorizes a handoff.
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean "
            f"(true/false); got {authorize!r} (refused "
            "named, nothing encoded or sent)")
    receipt, events, error = \
        _parse_awdaw_delivery_input(
            audit_watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(
        targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt,
                   1, MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused "
            "named; the retry budget is not silently "
            "extended)")
    cooldown_s = _int(
        "delivery_cooldown_s", delivery_cooldown_s, 0,
        MAX_AWDAW_DELIVERY_COOLDOWN_S)
    if isinstance(cooldown_s, dict):
        return cooldown_s
    quiet = _parse_csv_list("quiet_events", quiet_events,
                            40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; "
            "vocabulary: " + ",".join(AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS))
    # The shared default quiet set is no_change; for the
    # audit watch a baseline is also not an alert, so the
    # default expands to baseline+no_change, named --
    # unless the caller explicitly selected baseline in
    # deliver_events, which is an explicit override.
    default_quiet_expanded = (
        quiet == ["no_change"]
        and "baseline" not in selected)
    if default_quiet_expanded:
        quiet = ["baseline", "no_change"]
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_awdaw_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped refusal before any encoding is handed
    # anywhere; the refusal names the path, never value.
    for label, payload in (
            ("audit_watch_result", receipt),
            ("audit_watch_events", events),
            ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the "
                "audit-watch payload, targets, or "
                "rendered text (nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable "
                        "returning epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return "
                        "finite epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or "
                    "None")
    sender_kind = None
    fixture_sender = False
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
        if _secret_shaped(sender_kind, "sender_kind"):
            sender_kind = "injected_sender_redacted_named"
        fixture_sender = "fixture" in sender_kind.lower()
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    deliverable_names = [event["event"]
                         for event in deliverable]
    suppressed_names = [name for name in event_names
                        if name not in deliverable_names]
    fixture_as_live = "fixture_as_live" in event_names
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "dead_letter_named": False,
            "fixture_sender_named": fixture_sender,
            "provenance": _awdaw_delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        prior_issued = delivered_keys.get(dedupe_key)
        already = dedupe_key in delivered_keys
        redelivery = bool(
            already and cooldown_s > 0
            and prior_issued is not None
            and clock_now - prior_issued >= cooldown_s)
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = \
                suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif already and not redelivery and \
                cooldown_s > 0 and prior_issued is not None:
            row["status"] = "cooldown_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_s_named"] = cooldown_s
            row["prior_issued_at_epoch_named"] = \
                prior_issued
            row["retry_after_epoch"] = \
                prior_issued + cooldown_s
            row["prior_issued_in_future_named"] = \
                prior_issued > clock_now
        elif already and not redelivery:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_disabled_named"] = \
                cooldown_s == 0
            row["prior_issued_at_epoch_named"] = \
                prior_issued
        else:
            if redelivery:
                row["redelivery_after_cooldown_named"] = \
                    True
                row["cooldown_s_named"] = cooldown_s
                row["prior_issued_at_epoch_named"] = \
                    prior_issued
            payload = _render_awdaw_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload,
                                   "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload "
                    f"refused named at {found} (nothing "
                    "sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["dead_letter_named"] = True
                row["dead_letter_reason_named"] = \
                    "payload_too_large_named"
            elif not authorize:
                row["status"] = \
                    "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "audit_watch_delivery_audit_watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error":
                            "sender_exception_named: "
                            f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or ""
                        ).lower() not in (
                        set(_DELIVERY_SENDER_STATUSES)
                        | {"nack", "rejected", "failed"}):
                    answer = {
                        "status": "nack",
                        "error":
                            "invalid_sender_response_named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    provider_id = str(
                        answer["provider_id"])[:120]
                    row["provider_id_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            provider_id, "provider_id")
                        else provider_id)
                if sender_status in \
                        _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = \
                        f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    sender_error = str(
                        answer.get("error")
                        or "nack without error named"
                        )[:200]
                    row["sender_error_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            sender_error, "sender_error")
                        else sender_error)
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and \
                            attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan "
                                    "only; no scheduler "
                                    "runs it and no "
                                    "sleep happens here "
                                    "— the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = \
                            True
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "retries_exhausted_named"
                    else:
                        row["retryable_named"] = False
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "non_retryable_nack_named"
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    dead = [row for row in rows if row["dead_letter_named"]]
    suppressed_rows = [row for row in rows if row[
        "status"] in ("suppressed_quiet_named",
                      "duplicate_suppressed_named",
                      "cooldown_suppressed_named")]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif dead and len(dead) == len(rows):
        delivery_state = "dead_letter_named"
    elif suppressed_rows and len(suppressed_rows) == \
            len(rows):
        delivery_state = (
            "cooldown_suppressed_named" if any(
                row["status"]
                == "cooldown_suppressed_named"
                for row in rows)
            else "duplicate_suppressed_named")
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = \
            "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": _AWDAW_DELIVERY_KIND,
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash":
            previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "delivery_state": delivery_state,
        "cooldown_s": cooldown_s,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "dead_letter_named": bool(dead),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_kind_named": sender_kind,
        "fixture_sender_labelled_named":
            fixture_sender,
        "fixture_never_live_named": bool(
            fixture_sender or fixture_as_live),
        "fixture_as_live_named": fixture_as_live,
        "ack_means_fixed_named": False,
        "built_in_sender_named": False,
        "encode_only_without_injected_sender_named":
            sender is None,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != "
            "acked; a level is claimed only from the "
            "injected sender's own answer, and even "
            "acked is the sender's report, not this "
            "organ observing the far side; a fixture "
            "sender's ack is labelled fixture and is "
            "never live delivery"),
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(
            suppressed_names),
        "quiet_events_named": quiet,
        "default_quiet_expanded_named":
            default_quiet_expanded,
        "cooldown_s_named": cooldown_s,
        "cooldown_disabled_named": cooldown_s == 0,
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders "
            "and hash-binds audit-watch delivery audit-watch events and "
            "hands envelopes to a caller-injected "
            "sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender (the HTTP "
            "endpoint injects none, so endpoint proof "
            "is encode-only named and GET is a pure "
            "read), runs no scheduler, persists no "
            "dedupe/cooldown/chain state (the caller "
            "passes prior_delivery back), and claims "
            "no external or live delivery"),
        "provenance": _awdaw_delivery_prov(
            "hash-verified audit-watch delivery audit-watch receipt encoded "
            "per allowlisted channel; handoff via "
            "injected sender seam only")}



# --- Transit audit-watch delivery audit-watch delivery audit --
# Read-only audit over caller-owned audit-watch delivery
# audit-watch delivery results/receipts (the PR #181 seam):
# delivery, channel, and
# dedupe hash recomputation exactly as that seam issued them,
# ack/nack/partial/retry/dead-letter completeness,
# dedupe/cooldown violations, fixture-as-live critical,
# secret-echo refusal, closed finding vocabulary, hash
# receipt + verify, escaped digest. No sender is called, no
# socket opened, nothing persisted: MEM_READ, and the HTTP
# endpoint shape is a pure read. Even a clean verdict proves
# only internal consistency of caller-owned receipts under
# unkeyed sha256 -- not authenticity, not far-side receipt,
# and never that the underlying audit findings are fixed.
AWDAW_DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_hash_missing",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "built_in_sender_claimed",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "dead_letter_flag_mismatch",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "cooldown_row_mismatch",
    "redelivery_not_justified",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_labelling_mismatch",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
)
_AWDAW_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "built_in_sender_claimed",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AWDAW_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
_AWDAW_AUDIT_ENCODED_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "cooldown_suppressed_named", "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _awdaw_audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit"],
            "note": note}


def _awdaw_delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        audit_watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "audit_watch_result", audit_watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: audit-watch "
            "delivery audit-watch delivery result(s)/"
            "receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: paths only,
    # never values, in findings, digest, or receipt.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("audit_watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in AWDAW_DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical"
                    if code in _AWDAW_AUDIT_CRITICAL
                    else "info" if code in _AWDAW_AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional audit-watch receipt cross-binding, lenient: a
    # tampered audit-watch receipt is a finding, not a
    # refusal, because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("audit_watch_receipt_hash_missing",
                 detail="audit_watch_result carries no "
                        "receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("audit_watch_receipt_hash_mismatch",
                     detail="audit-watch receipt does not "
                            "bind spec/previous/snapshot/"
                            "events")
    # Prior chain context for this seam only, lenient: its
    # delivered dedupe keys and head anchor the audited
    # chain; foreign-seam or tampered priors are flagged,
    # never trusted silently.
    prior_delivered: dict[str, Any] = {}
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if prior_receipt.get("kind") not in (
                    None, _AWDAW_DELIVERY_KIND):
                flag("prior_receipt_kind_mismatch",
                     detail="prior receipt is from another "
                            "seam and does not dedupe this one")
            if _awdaw_delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior audit-watch delivery audit-watch delivery "
                            "receipt hash does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            issued_prior = prior_receipt.get("issued_at_epoch")
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get("dedupe_key"):
                        prior_delivered[row["dedupe_key"]] = \
                            issued_prior
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.setdefault(key, issued_prior)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "cooldown_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0, "fixture_receipts": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _awdaw_delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from audit-watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None, _AWDAW_DELIVERY_KIND):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"):
            flag("audit_watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash") != watch_hash:
            flag("audit_watch_receipt_mismatch", index,
                 detail="delivery binds a different "
                        "audit-watch receipt than supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim and fixture labelling: this organ never
        # claims external or live delivery, a scheduler,
        # persistence, or a built-in sender; a fixture
        # sender behind such a claim is fixture-as-live.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        fixture_sender = "fixture" in sender_kind.lower() \
            or item.get("fixture_sender_labelled_named") \
            is True
        if fixture_sender:
            counts["fixture_receipts"] += 1
            if item.get("fixture_sender_labelled_named") \
                    is not True or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_labelling_mismatch", index,
                     detail="fixture sender not labelled "
                            "fixture/never-live")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if fixture_sender:
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim; fixture is "
                            "never live")
        if item.get("built_in_sender_named") is True:
            flag("built_in_sender_claimed", index,
                 detail="seam has no built-in sender")
        if rows_present and item.get(
                "ack_means_fixed_named") is not False:
            flag("ack_claimed_fixed", index,
                 detail="ack_means_fixed_named is not "
                        "false; an ack never means the "
                        "underlying findings are fixed")
        if "fixture_as_live" in event_names and rows_present:
            if item.get("fixture_as_live_named") is not True \
                    or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_as_live_not_named", index,
                     detail="fixture_as_live event delivered "
                            "without never-live naming")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        dead_channels: list = []
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AWDAW_AUDIT_ENCODED_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "audit_watch_delivery_audit_watch_"
                    "receipt_hash": receipt.get(
                        "audit_watch_delivery_audit_"
                        "watch_receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named",
                          "cooldown_suppressed_named"):
                counts[{"duplicate_suppressed_named":
                        "duplicate_suppressed",
                        "cooldown_suppressed_named":
                        "cooldown_suppressed"}.get(
                            status, "quiet_suppressed")] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status in ("duplicate_suppressed_named",
                              "cooldown_suppressed_named") \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
                if status == "cooldown_suppressed_named":
                    prior_issued = row.get(
                        "prior_issued_at_epoch_named")
                    cooldown_named = row.get("cooldown_s_named")
                    retry_after = row.get("retry_after_epoch")
                    if not isinstance(
                            prior_issued, (int, float)) \
                            or not isinstance(
                                cooldown_named, (int, float)) \
                            or not isinstance(
                                retry_after, (int, float)) \
                            or abs(retry_after - (
                                prior_issued
                                + cooldown_named)) > 1:
                        flag("cooldown_row_mismatch", index,
                             channel,
                             "retry_after != prior_issued "
                             "+ cooldown")
            if row.get("redelivery_after_cooldown_named") \
                    is True:
                prior_issued = row.get(
                    "prior_issued_at_epoch_named")
                cooldown_named = row.get("cooldown_s_named")
                if dedupe_key not in prior_delivered \
                        or not isinstance(
                            prior_issued, (int, float)) \
                        or not isinstance(
                            cooldown_named, (int, float)) \
                        or issued is None \
                        or issued - prior_issued \
                        < cooldown_named:
                    flag("redelivery_not_justified", index,
                         channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness.
            row_dead = row.get("dead_letter_named") is True
            if status == "payload_too_large_named" \
                    and not row_dead:
                flag("dead_letter_flag_mismatch", index,
                     channel,
                     "over-cap payload not dead-lettered")
            if row_dead:
                dead_channels.append(channel)
                counts["dead_letters"] += 1
                dead_letters.append({
                    "receipt_index": index,
                    "channel": _audit_escape(channel, 40),
                    "dedupe_key": dedupe_key,
                    "attempt": attempt,
                    "reason_named": _audit_escape(
                        row.get("dead_letter_reason_named")
                        or "dead_letter_named"),
                    "disposition_named":
                        "dead_letter_unresolved_"
                        "operator_action_required"})
                flag("dead_letter_named_unresolved",
                     index, channel)
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if (exhausted or row.get(
                        "retryable_named") is False) \
                        and not row_dead:
                    flag("dead_letter_flag_mismatch", index,
                         channel,
                         "terminal nack not dead-lettered")
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                redelivery = row.get(
                    "redelivery_after_cooldown_named") is True
                if dedupe_key in prior_delivered \
                        and not redelivery:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe \
                        and not redelivery:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            if sorted(receipt.get(
                    "dead_letter_channel_names") or []) \
                    != sorted(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="receipt dead-letter channels "
                            "do not match rows")
            if item.get("dead_letter_named") is not None \
                    and bool(item.get("dead_letter_named")) \
                    != bool(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="result dead-letter flag does "
                            "not match rows")
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            suppressed_rows = [
                row for row in rows
                if isinstance(row, dict) and row.get(
                    "status") in (
                    "suppressed_quiet_named",
                    "duplicate_suppressed_named",
                    "cooldown_suppressed_named")]
            if not event_names:
                expected_states = {"suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif dead_channels and len(dead_channels) \
                    == len(rows):
                expected_states = {"dead_letter_named"}
            elif suppressed_rows and len(suppressed_rows) \
                    == len(rows):
                expected_states = {
                    "cooldown_suppressed_named",
                    "duplicate_suppressed_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "audit_watch_delivery_audit_watch_"
            "receipt_hash": supplied.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Audit-watch delivery audit-watch delivery "
        f"audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']} "
        f"partial={counts['partial_receipts']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; ack is not "
          "fixed; fixture is never live; receipt-only, "
          "no external send claimed.", 800)
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(AWDAW_DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned audit-watch "
            "delivery audit-watch delivery receipts: chain/channel/dedupe hashes "
            "are recomputed exactly as the delivery seam "
            "issued them, ack/nack/partial/retry/"
            "dead-letter completeness and dedupe/cooldown "
            "violations are named from a closed vocabulary, "
            "and fixture-as-live claims are critical; no "
            "sender is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent under unkeyed sha256 -- not "
            "authenticity, not that any far side received "
            "anything, and never that the underlying "
            "audit findings are fixed"),
        "provenance": _awdaw_audit_prov(
            "hash-chain recomputation over caller-owned "
            "audit-watch delivery audit-watch delivery "
            "receipts; receipt-only, "
            "no external send")}


def _parse_contours(contours: str) -> list[int] | dict:
    text = (contours or "15,30").strip()
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if not 1 <= len(parts) <= MAX_CONTOURS:
        return _bad(f"contours must be 1..{MAX_CONTOURS} "
                    "comma-separated minutes")
    values = []
    for part in parts:
        try:
            value = int(part)
        except ValueError:
            return _bad(f"contour {part!r} must be integer "
                        "minutes")
        if not 1 <= value <= MAX_MINUTES:
            return _bad(f"contour minutes must be "
                        f"1..{MAX_MINUTES}, got {value}")
        values.append(value)
    if values != sorted(set(values)):
        return _bad("contours must be strictly increasing")
    return values


def _convex_hull(points: list[tuple]) -> list[tuple]:
    """Monotone chain over (lon, lat); deterministic, local."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) \
            - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple] = []
    for p in pts:
        while len(lower) >= 2 \
                and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple] = []
    for p in reversed(pts):
        while len(upper) >= 2 \
                and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


_SECTORS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def _isochrone(lat: float, lon: float, profile: str,
               contour_minutes: list[int], radius: int,
               grid: int, fetch: Callable, now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    spacing = 2.0 * radius / (grid - 1)
    dlat = spacing / 111320.0
    coslat = max(0.01, abs(math.cos(math.radians(lat))))
    dlon = spacing / (111320.0 * coslat)
    half = grid // 2
    cells_pt = [(lat + (r - half) * dlat,
                 lon + (c - half) * dlon)
                for r in range(grid) for c in range(grid)]
    points = [(lat, lon)] + cells_pt
    url = (f"{base}/table/v1/driving/{_coord_str(points)}"
           f"?sources=0&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok":
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"isochrone table rung returned "
                         f"code {code!r}")
    durations = (data.get("durations") or [[]])[0]
    distances = (data.get("distances") or [[]])[0]
    if len(durations) != len(points):
        raise ValueError(
            f"isochrone table returned {len(durations)} "
            f"durations for {len(points)} points")
    cells, unreachable = [], 0
    for i, pt in enumerate(cells_pt):
        dur = durations[i + 1]
        dist = distances[i + 1] if i + 1 < len(distances) else None
        if dur is None:
            unreachable += 1
        cells.append({
            "latitude": round(pt[0], 6),
            "longitude": round(pt[1], 6),
            "duration_s": dur, "distance_m": dist,
            "straight_distance_m": round(
                _haversine_m((lat, lon), pt), 1),
            "within_contours_minutes": [
                m for m in contour_minutes
                if dur is not None and dur <= m * 60],
            "provenance": _prov("isochrone", now)})
    contours = []
    for minutes in contour_minutes:
        inside = [c for c in cells
                  if c["duration_s"] is not None
                  and c["duration_s"] <= minutes * 60]
        hull = _convex_hull(
            [(c["longitude"], c["latitude"]) for c in inside])
        ring = [[x, y] for x, y in hull]
        if len(ring) >= 3:
            ring = ring + [ring[0]]
        sectors = {name: 0.0 for name in _SECTORS}
        for cell in inside:
            dy = cell["latitude"] - lat
            dx = (cell["longitude"] - lon) * coslat
            if dx == 0 and dy == 0:
                continue
            bearing = (math.degrees(math.atan2(dx, dy))
                       + 360) % 360
            sector = _SECTORS[int((bearing + 22.5) // 45) % 8]
            sectors[sector] = max(
                sectors[sector], cell["straight_distance_m"])
        contours.append({
            "minutes": minutes,
            "reachable_cells": len(inside),
            "grid_cells": len(cells),
            "reachable_fraction": round(
                len(inside) / len(cells), 4) if cells else 0,
            "area_km2_estimate": round(
                len(inside) * spacing * spacing / 1e6, 3),
            "max_straight_distance_m": max(
                (c["straight_distance_m"] for c in inside),
                default=0.0),
            "sector_max_straight_distance_m": sectors,
            "hull_ring_lon_lat": ring,
            "provenance": _prov("isochrone", now)})
    return {"ok": True, "action": "isochrone",
            "point": {"latitude": lat, "longitude": lon},
            "profile": profile, "radius_m": radius,
            "grid": grid, "grid_spacing_m": round(spacing, 1),
            "contours": contours, "cells": cells,
            "unreachable_cells_named": unreachable,
            "method": (
                "sampled-grid OSRM table durations + local "
                "convex hull of reachable cell centres; not a "
                "network polygon, hull may include unreachable "
                "pockets, area is a cell-count estimate, "
                "durations are free-flow model estimates"),
            "provenance": _prov("isochrone", now)}


def _reachable(category: str, lat: float, lon: float,
               radius: int, minutes: int, profile: str,
               limit: int, fetch: Callable, now: float) -> dict:
    base = _osrm_base(profile)
    if isinstance(base, dict):
        return base
    places = _places(category, lat, lon, radius, MAX_LIMIT,
                     fetch, now)
    if not places.get("ok"):
        return places
    candidates = places["results"]
    if not candidates:
        return {"ok": True, "action": "reachable",
                "category": category,
                "point": {"latitude": lat, "longitude": lon},
                "minutes": minutes, "profile": profile,
                "radius_m": radius, "count": 0, "results": [],
                "candidates_considered_named": 0,
                "beyond_minutes_filtered_named": 0,
                "unreachable_named": 0, "empty_named": True,
                "provenance": _prov("reachable", now)}
    points = [(lat, lon)] + [(c["latitude"], c["longitude"])
                              for c in candidates]
    url = (f"{base}/table/v1/driving/{_coord_str(points)}"
           f"?sources=0&annotations=duration,distance")
    data = fetch(url)
    if not isinstance(data, dict) or data.get("code") != "Ok":
        code = data.get("code") if isinstance(data, dict) else "?"
        raise ValueError(f"reachable table rung returned "
                         f"code {code!r}")
    durations = (data.get("durations") or [[]])[0]
    distances = (data.get("distances") or [[]])[0]
    if len(durations) != len(points):
        raise ValueError(
            f"reachable table returned {len(durations)} "
            f"durations for {len(points)} points")
    rows, beyond, unreachable = [], 0, 0
    for i, cand in enumerate(candidates):
        dur = durations[i + 1]
        if dur is None:
            unreachable += 1
            continue
        if dur > minutes * 60:
            beyond += 1
            continue
        row = dict(cand)
        row["route_duration_s"] = dur
        row["route_distance_m"] = (
            distances[i + 1] if i + 1 < len(distances) else None)
        row["within_minutes"] = minutes
        row["provenance"] = _prov("reachable", now)
        rows.append(row)
    rows.sort(key=lambda r: r["route_duration_s"])
    return {"ok": True, "action": "reachable",
            "category": category,
            "point": {"latitude": lat, "longitude": lon},
            "minutes": minutes, "profile": profile,
            "radius_m": radius,
            "count": min(len(rows), limit),
            "reachable_named": len(rows),
            "truncated_named": len(rows) > limit,
            "candidates_considered_named": len(candidates),
            "beyond_minutes_filtered_named": beyond,
            "unreachable_named": unreachable,
            "results": rows[:limit],
            "empty_named": len(rows) == 0,
            "note": ("candidates are bounded by the "
                     "straight-line search radius_m; durations "
                     "are free-flow model estimates"),
            "provenance": _prov("reachable", now)}


_PUBCHEM_PROPS = ("MolecularFormula,MolecularWeight,IUPACName,"
                  "CanonicalSMILES,XLogP,HBondDonorCount,"
                  "HBondAcceptorCount,RotatableBondCount,TPSA")


def _compound(query: str, fetch: Callable, now: float) -> dict:
    if query.isdigit():
        ident = f"cid/{query}"
    elif re.search(r"[=#\[\]()/\\]", query):
        ident = "smiles/" + urllib.parse.quote(query, safe="")
    else:
        ident = "name/" + urllib.parse.quote(query, safe="")
    data = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/"
                 f"{ident}/property/{_PUBCHEM_PROPS}/JSON")
    props = ((data or {}).get("PropertyTable") or {}).get(
        "Properties") or []
    if not props:
        raise ValueError(f"compound rung found nothing for {query!r}")
    row = props[0]
    synonyms: list[str] = []
    try:
        syn = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/"
                    f"compound/cid/{row.get('CID')}/synonyms/JSON")
        synonyms = (((syn or {}).get("InformationList") or {})
                    .get("Information") or [{}])[0].get(
                        "Synonym", [])[:10]
    except Exception:
        synonyms = []
    local = molar_mass_of(row.get("MolecularFormula") or "")
    return {"ok": True, "action": "compound", "query": query,
            "cid": row.get("CID"),
            "molecular_formula": row.get("MolecularFormula"),
            "molecular_weight": row.get("MolecularWeight"),
            "iupac_name": row.get("IUPACName"),
            "smiles": row.get("ConnectivitySMILES")
            or row.get("CanonicalSMILES"),
            "xlogp": row.get("XLogP"),
            "h_bond_donors": row.get("HBondDonorCount"),
            "h_bond_acceptors": row.get("HBondAcceptorCount"),
            "rotatable_bonds": row.get("RotatableBondCount"),
            "tpsa": row.get("TPSA"),
            "synonyms": synonyms,
            "local_molar_mass_check": (
                local.get("molar_mass_g_per_mol")
                if "ok" not in local else None),
            "provenance": _prov("compound", now)}


def _formula_search(formula: str, limit: int, fetch: Callable,
                    now: float) -> dict:
    comp = parse_formula(formula)
    if "ok" in comp:
        return comp
    data = fetch("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/"
                 f"fastformula/{urllib.parse.quote(formula, safe='')}"
                 f"/property/MolecularFormula,MolecularWeight,"
                 f"IUPACName/JSON?MaxRecords={limit}")
    props = ((data or {}).get("PropertyTable") or {}).get(
        "Properties") or []
    rows = [{"cid": p.get("CID"),
             "molecular_formula": p.get("MolecularFormula"),
             "molecular_weight": p.get("MolecularWeight"),
             "iupac_name": p.get("IUPACName"),
             "provenance": _prov("formula", now)} for p in props]
    return {"ok": True, "action": "formula", "formula": formula,
            "count": len(rows), "results": rows,
            "empty_named": len(rows) == 0,
            "provenance": _prov("formula", now)}


def _element(query: str, now: float) -> dict:
    q = query.strip()
    found = None
    if q.isdigit():
        z = int(q)
        found = next((e for e in ELEMENTS.values()
                      if e["atomic_number"] == z), None)
    elif q in ELEMENTS:
        found = ELEMENTS[q]
    elif q.capitalize() in ELEMENTS:
        found = ELEMENTS[q.capitalize()]
    else:
        found = _ELEMENT_BY_NAME.get(q.lower())
    if found is None:
        return _bad(f"unknown element {query!r}; use symbol, name, "
                    "or atomic number 1..118")
    out = dict(found)
    out["electron_configuration_aufbau"] = _electron_config(
        found["atomic_number"])
    out["configuration_exception_named"] = \
        found["symbol"] in _CONFIG_EXCEPTIONS
    return {"ok": True, "action": "element", "element": out,
            "provenance": _prov("element", now)}


def _parse_points(text: str) -> list[tuple] | dict:
    """'lat,lon;lat,lon' -> points, caps refused named."""
    if not isinstance(text, str) or not text.strip():
        return _bad("points must be 'lat,lon;lat,lon'")
    parts = [p.strip() for p in text.split(";") if p.strip()]
    if not 1 <= len(parts) <= MAX_POINTS:
        return _bad(f"points must be 1..{MAX_POINTS} entries")
    points = []
    for part in parts:
        bits = part.split(",")
        if len(bits) != 2:
            return _bad(f"point {part!r} must be 'lat,lon'")
        try:
            la, lo = float(bits[0]), float(bits[1])
        except ValueError:
            return _bad(f"point {part!r} has non-numeric coordinates")
        checked = _point(la, lo)
        if isinstance(checked, dict):
            return checked
        points.append(checked)
    return points


# --- Transit audit-watch delivery audit-watch delivery audit watch --
# The PR #189 audit above audits one caller-owned audit-watch
# delivery audit-watch delivery chain; this successor watches
# that audit across
# polls, in the shape the delivery audit watch established:
# sealed hashed thresholds, caller-owned previous receipt
# hash-verified strict, nine named events over finding-code
# and count deltas, current audit supplied or derived by
# re-running the audit, verify re-derives, receipt-only
# delivery. MEM_READ pure read: no sender parameter is
# consulted, no socket opened, nothing persisted, no
# scheduler or external send claimed, and the endpoint GET
# is pure-read by construction. A fixture sender claimed
# live is critical every poll while present and never
# counted as live delivery; an ack never means the
# underlying audit findings are fixed.
AWDAW_DELIVERY_AUDIT_WATCH_EVENTS = AUDIT_WATCH_EVENTS
_AWDAW_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "cooldown_suppressed",
    "quiet_suppressed", "partial_receipts", "dead_letters",
    "retry_pending", "retry_overdue", "fixture_receipts",
)
_AWDAW_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
    "fixture_as_live_not_named",
})
_AWDAW_AUDIT_WATCH_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_receipt")
_AWDAW_AUDIT_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_receipt")


def _awdaw_audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch"],
            "note": note}


def _awdaw_audit_finding_severity(code: str) -> str:
    if code in _AWDAW_AUDIT_CRITICAL:
        return "critical"
    if code in _AWDAW_AUDIT_INFO:
        return "info"
    return "major"


def _awdaw_audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _awdaw_audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified audit-watch delivery audit-watch delivery audit receipt into
    the comparable snapshot: finding codes with severities,
    severity/count totals, ack rate over handed-off rows,
    dead letters, fixture flag, chain head. Anything
    structurally unusable or inconsistent with the closed
    finding vocabulary is a named error, never repaired or
    defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (None, _AWDAW_AUDIT_KIND):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _awdaw_audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    if any(c not in AWDAW_DELIVERY_AUDIT_FINDINGS
           for c in codes):
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _awdaw_audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AWDAW_AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AWDAW_AUDIT_FIXTURE_CODES & set(codes)),
        "ack_claimed_fixed_named":
            "ack_claimed_fixed" in codes,
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _validate_awdaw_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape and internal
    consistency are still checked named before any
    comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch delivery audit "
                    "watch snapshot must be an object or "
                    "null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in AWDAW_DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous snapshot finding_codes "
                    "outside the closed vocabulary "
                    "(refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AWDAW_AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous snapshot counts unusable "
                    "(refused named)")
    if snapshot.get("dead_letters") != \
            counts.get("dead_letters", 0):
        return _bad("previous snapshot dead_letters "
                    "inconsistent with counts (refused "
                    "named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous snapshot ack_rate must be "
                    "0..1 or null (refused named)")
    denominator = counts.get("acked", 0) + \
        counts.get("received", 0) + \
        counts.get("handed_off", 0)
    expected_rate = (
        round(counts.get("acked", 0) / denominator, 6)
        if denominator else None)
    if rate != expected_rate:
        return _bad("previous snapshot ack_rate "
                    "inconsistent with counts (refused "
                    "named)")
    if snapshot.get("fixture_as_live_named") is not bool(
            _AWDAW_AUDIT_FIXTURE_CODES & set(codes)):
        return _bad("previous snapshot fixture flag "
                    "inconsistent with finding codes "
                    "(refused named)")
    if snapshot.get("ack_claimed_fixed_named") is not (
            "ack_claimed_fixed" in codes):
        return _bad("previous snapshot ack-claimed-fixed "
                    "flag inconsistent with finding codes "
                    "(refused named; ack is never fixed)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous snapshot verdict outside "
                    "clean|attention|invalid (refused "
                    "named)")
    return None


def _parse_previous_awdaw_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch delivery audit-watch delivery audit watch result/receipt,
    or a whole audit-watch delivery audit result / bare
    audit receipt (baseline snapshot), dict or JSON string.
    Hash verification is strict: tampered caller state is
    refused named, never compared unverified."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch delivery audit "
            "watch receipt/result or an audit receipt/"
            "result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch",
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior watch receipt/result or a prior "
            "audit receipt/result"))
    kind = receipt.get("kind")
    if kind == _AWDAW_AUDIT_WATCH_KIND or (
            "snapshot" in receipt
            and kind != _AWDAW_AUDIT_KIND):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch delivery "
                        "audit watch receipt hash mismatch: "
                        "the receipt does not bind its "
                        "spec/previous/snapshot/events "
                        "(tampered or mismatched state "
                        "refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_awdaw_audit_snapshot(
                snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                None)
    snapshot, snap_name = _awdaw_audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, audit_watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    # Secret-shaped input is refused by path before any
    # comparison, event, digest, or receipt can carry a
    # credential; the value is never echoed.
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("audit_watch_result", audit_watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or "
                "receipt a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_awdaw_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _awdaw_audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_" \
                "audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = \
            _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                audit_watch_result, "", audit_cooldown_s,
                audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _awdaw_audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in \
            AWDAW_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _awdaw_audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAW_AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live "
                            "delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            prev_fixture = bool(
                _AWDAW_AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAW_AUDIT_FIXTURE_CODES
                         & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": _AWDAW_AUDIT_WATCH_KIND,
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied watch receipt by re-deriving: its
    # hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Audit-watch delivery audit-watch delivery "
        "audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(
            AWDAW_DELIVERY_AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent under unkeyed "
            "sha256 and unchanged at threshold — never "
            "authenticity, never that any far side "
            "received anything, never that the underlying "
            "audit findings are fixed, and no sender, "
            "socket, scheduler, or persistence is "
            "claimed"),
        "provenance": _awdaw_audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, MEM_READ, "
            "no external send")}


# --- Transit audit-watch delivery audit-watch delivery audit watch delivery seam --
# The audit-watch delivery audit-watch delivery audit watch above (PR #203)
# stays receipt-only; this successor encodes its
# hash-verified result for an
# allowlisted channel and, only under strict boolean
# authorization, hands the envelope to a caller-injected
# sender. There is no built-in telegram/whatsapp/http/file
# sender in this organ and the HTTP endpoint injects none,
# so endpoint proof is encode-only named and a GET is a
# pure read. Proof levels are the delivery seam's and are
# never upgraded: encoded != handed_off != received !=
# acked. Dedupe/cooldown state and the receipt chain are
# caller-owned via prior_delivery; no scheduler,
# persistence, or live delivery is claimed, and a fixture
# sender is labelled fixture and never live.
MAX_AWDAWD_DELIVERY_COOLDOWN_S = \
    MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S
_AWDAWD_DELIVERY_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_receipt")


def _awdawd_delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery"],
            "note": note}


def _parse_awdawd_delivery_input(value: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch_delivery_audit_watch_
    delivery_audit_watch_delivery_audit_watch result or
    its bare receipt, dict or JSON string. The receipt
    hash is verified exactly as the audit watch issues it
    (spec + previous_hash + snapshot + event_names); a
    tampered receipt is refused named and nothing is
    encoded from it. Events, when supplied, must match
    the hash-bound event_names in order; a bare receipt
    carries names only, detail absent named."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None, _bad(
            "audit_watch_result is required: a "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch "
            "result or its receipt")
    obj, error = _parse_audit_input(
        "audit_watch_result", value)
    if error:
        return None, None, error
    if not isinstance(obj, dict):
        return None, None, _bad(
            "audit_watch_result must be an object or JSON "
            "string carrying an audit-watch result/receipt")
    if obj.get("action") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch"):
        return None, None, _bad(
            "audit_watch_result action must be "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch "
            "(an earlier watch/audit/"
            "delivery result is not this audit-watch "
            "result; refused named)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "audit_watch_result carries no audit-watch "
            "receipt with a receipt_hash; delivery binds "
            "to the hash-verified receipt, never to "
            "unverified event text")
    if receipt.get("kind") not in (
            None, _AWDAW_AUDIT_WATCH_KIND):
        return None, None, _bad(
            "audit_watch_result receipt kind must be "
            + _AWDAW_AUDIT_WATCH_KIND + " (refused named)")
    if receipt.get("receipt_version") not in (None, 1):
        return None, None, _bad(
            "audit_watch_result receipt_version "
            "unsupported (refused named)")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "audit-watch receipt hash mismatch: the "
            "receipt does not bind its spec/previous/"
            "snapshot/events (tampered or mismatched "
            "receipt refused named; nothing encoded or "
            "sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names)
            <= len(AWDAW_DELIVERY_AUDIT_WATCH_EVENTS)) or any(
            name not in AWDAW_DELIVERY_AUDIT_WATCH_EVENTS
            for name in event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must be 1.."
            f"{len(AWDAW_DELIVERY_AUDIT_WATCH_EVENTS)} names from the "
            "audit-watch event vocabulary: "
            + ",".join(AWDAW_DELIVERY_AUDIT_WATCH_EVENTS)
            + " (a verify-only receipt with no events "
            "has nothing to deliver, refused named)")
    if len(set(event_names)) != len(event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must not "
            "repeat entries (refused named)")
    snapshot = receipt.get("snapshot")
    if isinstance(snapshot, dict) and not snapshot.get(
            "rung_down_named"):
        snap_error = _validate_awdaw_audit_snapshot(snapshot)
        if snap_error:
            return None, None, snap_error
    elif snapshot is not None and not isinstance(
            snapshot, dict):
        return None, None, _bad(
            "audit-watch receipt snapshot must be an "
            "object or null (refused named)")
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance":
                       _awdawd_delivery_prov(
                           "event name from hash-verified "
                           "audit-watch receipt; detail "
                           "absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "audit_watch_result events must match the "
            "receipt event_names in order (events "
            "outside the hash-bound receipt are refused "
            "named)")
    return receipt, events, None


def _awdawd_delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "new_finding":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- new_finding: {codes}"
    if name == "finding_resolved":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- finding_resolved: {codes}"
    if name == "dead_letter_growth":
        return ("- dead_letter_growth: "
                f"{event.get('previous_dead_letters')}"
                f" -> {event.get('current_dead_letters')}"
                f" (delta {event.get('dead_letter_delta')})")
    if name == "ack_rate_drop":
        return ("- ack_rate_drop: "
                f"{event.get('previous_ack_rate')} -> "
                f"{event.get('current_ack_rate')} "
                "triggers "
                + ",".join(event.get("triggers_named")
                           or []))
    if name == "fixture_as_live":
        return ("- fixture_as_live: fixture/external "
                "claim flags present; never treated as "
                "live delivery")
    if name == "recovered":
        reasons = ",".join(
            event.get("reasons_named") or []) or \
            str(event.get("detail") or "")[:160]
        return f"- recovered: {reasons}"
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline":
        return ("- baseline: audit-watch baseline "
                f"verdict {event.get('current_verdict')}")
    if name == "no_change":
        return ("- no_change: verdict "
                f"{event.get('current_verdict')}")
    return f"- {name}"


def _render_awdawd_delivery(
        channel: str, receipt: dict, events: list,
        dedupe_key: str) -> str:
    """Plain-word rendering per channel, encoding only:
    proof level encoded, nothing sent. Caller-controlled
    text (spec label, finding codes, rung error) is
    escaped so it cannot forge lines or markup."""
    spec = receipt.get("spec") or {}
    label = _audit_escape(spec.get("label") or
                          "delivery audit watch delivery "
                          "audit watch delivery audit watch",
                          80)
    snapshot = receipt.get("snapshot") or {}
    if snapshot.get("rung_down_named"):
        snapshot = snapshot.get("carried_snapshot") or {}
    verdict = _audit_escape(
        snapshot.get("verdict") or "unknown", 40)
    lines = [_audit_escape(
        _awdawd_delivery_event_line(event), 400)
        for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery",
            "label": label, "verdict": verdict,
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "finding_codes":
                snapshot.get("finding_codes") or [],
            "dead_letters": snapshot.get("dead_letters"),
            "ack_rate": snapshot.get("ack_rate"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = (f"Delivery audit watch delivery audit "
             f"watch delivery audit watch: {label} "
             f"({verdict})")
    body = "\n".join(lines)
    footer = (f"audit-watch delivery audit-watch delivery audit-watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash: "
            f"{receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_awdawd_delivery(prior: Any) -> tuple:
    """({dedupe_key: issued_at_epoch_or_None},
    previous_delivery_hash, error). Caller-owned dedupe/
    cooldown/chain state for this seam only: a prior
    audit-watch-delivery result, its receipt, or a list
    of either (<=20), dict or JSON string. Each prior
    receipt hash is verified; a tampered prior, or a
    receipt from another seam (watch delivery, audit,
    audit watch), is refused named rather than trusted
    for dedupe. Only rows the sender seam accepted
    (handed_off or above) count as delivered: an
    encoded-only, suppressed, or nacked row must not
    suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return {}, None, None
    obj, error = _parse_audit_input("prior_delivery", prior)
    if error:
        return {}, None, error
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return {}, None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: dict = {}
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return {}, None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return {}, None, _bad(
                "prior_delivery entry carries no "
                "audit-watch-delivery receipt_hash "
                "(unverified dedupe state refused named)")
        if receipt.get("kind") not in (
                None, _AWDAWD_DELIVERY_KIND):
            return {}, None, _bad(
                "prior_delivery receipt kind must be "
                + _AWDAWD_DELIVERY_KIND
                + " (a receipt from another seam does "
                "not dedupe this one; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt.get("audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return {}, None, _bad(
                "prior audit-watch-delivery receipt hash "
                "mismatch (tampered dedupe/cooldown/"
                "chain state refused named)")
        previous_hash = receipt["receipt_hash"]
        issued = receipt.get("issued_at_epoch")
        if isinstance(issued, bool) or not isinstance(
                issued, (int, float)) or not math.isfinite(
                issued):
            issued = None
        keys = list(receipt.get("delivered_dedupe_keys")
                    or [])
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                keys.append(row["dedupe_key"])
        for key in keys:
            if isinstance(key, str) and (
                    key not in delivered
                    or (issued is not None and (
                        delivered[key] is None
                        or issued > delivered[key]))):
                delivered[key] = issued
    return delivered, previous_hash, None


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        audit_watch_result: Any, authorize: Any,
        channels: Any, targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        delivery_cooldown_s: Any, prior_delivery: Any,
        sender: Callable | None, clock: Callable | None,
        now: float) -> dict[str, Any]:
    # Strict authorization, exactly as the watch delivery
    # seam: only boolean True authorizes a handoff.
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean "
            f"(true/false); got {authorize!r} (refused "
            "named, nothing encoded or sent)")
    receipt, events, error = \
        _parse_awdawd_delivery_input(
            audit_watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(
        targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt,
                   1, MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused "
            "named; the retry budget is not silently "
            "extended)")
    cooldown_s = _int(
        "delivery_cooldown_s", delivery_cooldown_s, 0,
        MAX_AWDAWD_DELIVERY_COOLDOWN_S)
    if isinstance(cooldown_s, dict):
        return cooldown_s
    quiet = _parse_csv_list("quiet_events", quiet_events,
                            40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in AWDAW_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; "
            "vocabulary: " + ",".join(AWDAW_DELIVERY_AUDIT_WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in AWDAW_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(AWDAW_DELIVERY_AUDIT_WATCH_EVENTS))
    # The shared default quiet set is no_change; for the
    # audit watch a baseline is also not an alert, so the
    # default expands to baseline+no_change, named --
    # unless the caller explicitly selected baseline in
    # deliver_events, which is an explicit override.
    default_quiet_expanded = (
        quiet == ["no_change"]
        and "baseline" not in selected)
    if default_quiet_expanded:
        quiet = ["baseline", "no_change"]
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_awdawd_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped refusal before any encoding is handed
    # anywhere; the refusal names the path, never value.
    for label, payload in (
            ("audit_watch_result", receipt),
            ("audit_watch_events", events),
            ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the "
                "audit-watch payload, targets, or "
                "rendered text (nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable "
                        "returning epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return "
                        "finite epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or "
                    "None")
    sender_kind = None
    fixture_sender = False
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
        if _secret_shaped(sender_kind, "sender_kind"):
            sender_kind = "injected_sender_redacted_named"
        fixture_sender = "fixture" in sender_kind.lower()
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    deliverable_names = [event["event"]
                         for event in deliverable]
    suppressed_names = [name for name in event_names
                        if name not in deliverable_names]
    fixture_as_live = "fixture_as_live" in event_names
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "dead_letter_named": False,
            "fixture_sender_named": fixture_sender,
            "provenance": _awdawd_delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        prior_issued = delivered_keys.get(dedupe_key)
        already = dedupe_key in delivered_keys
        redelivery = bool(
            already and cooldown_s > 0
            and prior_issued is not None
            and clock_now - prior_issued >= cooldown_s)
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = \
                suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif already and not redelivery and \
                cooldown_s > 0 and prior_issued is not None:
            row["status"] = "cooldown_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_s_named"] = cooldown_s
            row["prior_issued_at_epoch_named"] = \
                prior_issued
            row["retry_after_epoch"] = \
                prior_issued + cooldown_s
            row["prior_issued_in_future_named"] = \
                prior_issued > clock_now
        elif already and not redelivery:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_disabled_named"] = \
                cooldown_s == 0
            row["prior_issued_at_epoch_named"] = \
                prior_issued
        else:
            if redelivery:
                row["redelivery_after_cooldown_named"] = \
                    True
                row["cooldown_s_named"] = cooldown_s
                row["prior_issued_at_epoch_named"] = \
                    prior_issued
            payload = _render_awdawd_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload,
                                   "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload "
                    f"refused named at {found} (nothing "
                    "sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["dead_letter_named"] = True
                row["dead_letter_reason_named"] = \
                    "payload_too_large_named"
            elif not authorize:
                row["status"] = \
                    "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error":
                            "sender_exception_named: "
                            f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or ""
                        ).lower() not in (
                        set(_DELIVERY_SENDER_STATUSES)
                        | {"nack", "rejected", "failed"}):
                    answer = {
                        "status": "nack",
                        "error":
                            "invalid_sender_response_named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    provider_id = str(
                        answer["provider_id"])[:120]
                    row["provider_id_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            provider_id, "provider_id")
                        else provider_id)
                if sender_status in \
                        _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = \
                        f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    sender_error = str(
                        answer.get("error")
                        or "nack without error named"
                        )[:200]
                    row["sender_error_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            sender_error, "sender_error")
                        else sender_error)
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and \
                            attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan "
                                    "only; no scheduler "
                                    "runs it and no "
                                    "sleep happens here "
                                    "— the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = \
                            True
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "retries_exhausted_named"
                    else:
                        row["retryable_named"] = False
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "non_retryable_nack_named"
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    dead = [row for row in rows if row["dead_letter_named"]]
    suppressed_rows = [row for row in rows if row[
        "status"] in ("suppressed_quiet_named",
                      "duplicate_suppressed_named",
                      "cooldown_suppressed_named")]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif dead and len(dead) == len(rows):
        delivery_state = "dead_letter_named"
    elif suppressed_rows and len(suppressed_rows) == \
            len(rows):
        delivery_state = (
            "cooldown_suppressed_named" if any(
                row["status"]
                == "cooldown_suppressed_named"
                for row in rows)
            else "duplicate_suppressed_named")
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = \
            "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": _AWDAWD_DELIVERY_KIND,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash":
            previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "delivery_state": delivery_state,
        "cooldown_s": cooldown_s,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "dead_letter_named": bool(dead),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_kind_named": sender_kind,
        "fixture_sender_labelled_named":
            fixture_sender,
        "fixture_never_live_named": bool(
            fixture_sender or fixture_as_live),
        "fixture_as_live_named": fixture_as_live,
        "ack_means_fixed_named": False,
        "built_in_sender_named": False,
        "encode_only_without_injected_sender_named":
            sender is None,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != "
            "acked; a level is claimed only from the "
            "injected sender's own answer, and even "
            "acked is the sender's report, not this "
            "organ observing the far side; a fixture "
            "sender's ack is labelled fixture and is "
            "never live delivery"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(
            suppressed_names),
        "quiet_events_named": quiet,
        "default_quiet_expanded_named":
            default_quiet_expanded,
        "cooldown_s_named": cooldown_s,
        "cooldown_disabled_named": cooldown_s == 0,
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders "
            "and hash-binds audit-watch delivery audit-watch delivery audit-watch events and "
            "hands envelopes to a caller-injected "
            "sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender (the HTTP "
            "endpoint injects none, so endpoint proof "
            "is encode-only named and GET is a pure "
            "read), runs no scheduler, persists no "
            "dedupe/cooldown/chain state (the caller "
            "passes prior_delivery back), and claims "
            "no external or live delivery"),
        "provenance": _awdawd_delivery_prov(
            "hash-verified audit-watch delivery audit-watch delivery audit-watch receipt encoded "
            "per allowlisted channel; handoff via "
            "injected sender seam only")}


# --- Transit audit-watch delivery audit-watch delivery --
# --- audit watch delivery audit (read-only) ----------------
# Read-only audit over caller-owned audit-watch delivery
# audit-watch delivery audit-watch delivery results/receipts
# (the PR #214 seam, stacked on PR #203):
# delivery, channel, and
# dedupe hash recomputation exactly as that seam issued them,
# ack/nack/partial/retry/dead-letter completeness,
# dedupe/cooldown violations, fixture-as-live critical,
# secret-echo refusal, closed finding vocabulary, hash
# receipt + verify, escaped digest. No sender is called, no
# socket opened, nothing persisted: MEM_READ, and the HTTP
# endpoint shape is a pure read. Even a clean verdict proves
# only internal consistency of caller-owned receipts under
# unkeyed sha256 -- not authenticity, not far-side receipt,
# and never that the underlying audit findings are fixed.
AWDAWD_DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_hash_missing",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "built_in_sender_claimed",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "dead_letter_flag_mismatch",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "cooldown_row_mismatch",
    "redelivery_not_justified",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_labelling_mismatch",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
)
_AWDAWD_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "built_in_sender_claimed",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AWDAWD_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
_AWDAWD_AUDIT_ENCODED_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "cooldown_suppressed_named", "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _awdawd_audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit"],
            "note": note}


def _awdawd_delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        audit_watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "audit_watch_result", audit_watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: audit-watch "
            "delivery audit-watch delivery audit-watch "
            "delivery result(s)/"
            "receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: paths only,
    # never values, in findings, digest, or receipt.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("audit_watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in AWDAWD_DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical"
                    if code in _AWDAWD_AUDIT_CRITICAL
                    else "info" if code in _AWDAWD_AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional audit-watch receipt cross-binding, lenient: a
    # tampered audit-watch receipt is a finding, not a
    # refusal, because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("audit_watch_receipt_hash_missing",
                 detail="audit_watch_result carries no "
                        "receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("audit_watch_receipt_hash_mismatch",
                     detail="audit-watch receipt does not "
                            "bind spec/previous/snapshot/"
                            "events")
    # Prior chain context for this seam only, lenient: its
    # delivered dedupe keys and head anchor the audited
    # chain; foreign-seam or tampered priors are flagged,
    # never trusted silently.
    prior_delivered: dict[str, Any] = {}
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if prior_receipt.get("kind") not in (
                    None, _AWDAWD_DELIVERY_KIND):
                flag("prior_receipt_kind_mismatch",
                     detail="prior receipt is from another "
                            "seam and does not dedupe this one")
            if _awdawd_delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior audit-watch delivery audit-watch "
                            "delivery audit-watch delivery "
                            "receipt hash does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            issued_prior = prior_receipt.get("issued_at_epoch")
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get("dedupe_key"):
                        prior_delivered[row["dedupe_key"]] = \
                            issued_prior
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.setdefault(key, issued_prior)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "cooldown_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0, "fixture_receipts": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _awdawd_delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from audit-watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None, _AWDAWD_DELIVERY_KIND):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash"):
            flag("audit_watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash") != watch_hash:
            flag("audit_watch_receipt_mismatch", index,
                 detail="delivery binds a different "
                        "audit-watch receipt than supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in AWDAW_DELIVERY_AUDIT_WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim and fixture labelling: this organ never
        # claims external or live delivery, a scheduler,
        # persistence, or a built-in sender; a fixture
        # sender behind such a claim is fixture-as-live.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        fixture_sender = "fixture" in sender_kind.lower() \
            or item.get("fixture_sender_labelled_named") \
            is True
        if fixture_sender:
            counts["fixture_receipts"] += 1
            if item.get("fixture_sender_labelled_named") \
                    is not True or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_labelling_mismatch", index,
                     detail="fixture sender not labelled "
                            "fixture/never-live")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if fixture_sender:
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim; fixture is "
                            "never live")
        if item.get("built_in_sender_named") is True:
            flag("built_in_sender_claimed", index,
                 detail="seam has no built-in sender")
        if rows_present and item.get(
                "ack_means_fixed_named") is not False:
            flag("ack_claimed_fixed", index,
                 detail="ack_means_fixed_named is not "
                        "false; an ack never means the "
                        "underlying findings are fixed")
        if "fixture_as_live" in event_names and rows_present:
            if item.get("fixture_as_live_named") is not True \
                    or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_as_live_not_named", index,
                     detail="fixture_as_live event delivered "
                            "without never-live naming")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        dead_channels: list = []
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AWDAWD_AUDIT_ENCODED_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_receipt_hash": receipt.get(
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named",
                          "cooldown_suppressed_named"):
                counts[{"duplicate_suppressed_named":
                        "duplicate_suppressed",
                        "cooldown_suppressed_named":
                        "cooldown_suppressed"}.get(
                            status, "quiet_suppressed")] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status in ("duplicate_suppressed_named",
                              "cooldown_suppressed_named") \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
                if status == "cooldown_suppressed_named":
                    prior_issued = row.get(
                        "prior_issued_at_epoch_named")
                    cooldown_named = row.get("cooldown_s_named")
                    retry_after = row.get("retry_after_epoch")
                    if not isinstance(
                            prior_issued, (int, float)) \
                            or not isinstance(
                                cooldown_named, (int, float)) \
                            or not isinstance(
                                retry_after, (int, float)) \
                            or abs(retry_after - (
                                prior_issued
                                + cooldown_named)) > 1:
                        flag("cooldown_row_mismatch", index,
                             channel,
                             "retry_after != prior_issued "
                             "+ cooldown")
            if row.get("redelivery_after_cooldown_named") \
                    is True:
                prior_issued = row.get(
                    "prior_issued_at_epoch_named")
                cooldown_named = row.get("cooldown_s_named")
                if dedupe_key not in prior_delivered \
                        or not isinstance(
                            prior_issued, (int, float)) \
                        or not isinstance(
                            cooldown_named, (int, float)) \
                        or issued is None \
                        or issued - prior_issued \
                        < cooldown_named:
                    flag("redelivery_not_justified", index,
                         channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness.
            row_dead = row.get("dead_letter_named") is True
            if status == "payload_too_large_named" \
                    and not row_dead:
                flag("dead_letter_flag_mismatch", index,
                     channel,
                     "over-cap payload not dead-lettered")
            if row_dead:
                dead_channels.append(channel)
                counts["dead_letters"] += 1
                dead_letters.append({
                    "receipt_index": index,
                    "channel": _audit_escape(channel, 40),
                    "dedupe_key": dedupe_key,
                    "attempt": attempt,
                    "reason_named": _audit_escape(
                        row.get("dead_letter_reason_named")
                        or "dead_letter_named"),
                    "disposition_named":
                        "dead_letter_unresolved_"
                        "operator_action_required"})
                flag("dead_letter_named_unresolved",
                     index, channel)
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if (exhausted or row.get(
                        "retryable_named") is False) \
                        and not row_dead:
                    flag("dead_letter_flag_mismatch", index,
                         channel,
                         "terminal nack not dead-lettered")
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                redelivery = row.get(
                    "redelivery_after_cooldown_named") is True
                if dedupe_key in prior_delivered \
                        and not redelivery:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe \
                        and not redelivery:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            if sorted(receipt.get(
                    "dead_letter_channel_names") or []) \
                    != sorted(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="receipt dead-letter channels "
                            "do not match rows")
            if item.get("dead_letter_named") is not None \
                    and bool(item.get("dead_letter_named")) \
                    != bool(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="result dead-letter flag does "
                            "not match rows")
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            suppressed_rows = [
                row for row in rows
                if isinstance(row, dict) and row.get(
                    "status") in (
                    "suppressed_quiet_named",
                    "duplicate_suppressed_named",
                    "cooldown_suppressed_named")]
            if not event_names:
                expected_states = {"suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif dead_channels and len(dead_channels) \
                    == len(rows):
                expected_states = {"dead_letter_named"}
            elif suppressed_rows and len(suppressed_rows) \
                    == len(rows):
                expected_states = {
                    "cooldown_suppressed_named",
                    "duplicate_suppressed_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_receipt_hash": supplied.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Audit-watch delivery audit-watch delivery "
        f"audit-watch delivery audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']} "
        f"partial={counts['partial_receipts']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; ack is not "
          "fixed; fixture is never live; receipt-only, "
          "no external send claimed.", 800)
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(AWDAWD_DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned audit-watch "
            "delivery audit-watch delivery audit-watch "
            "delivery receipts: chain/channel/dedupe hashes "
            "are recomputed exactly as the delivery seam "
            "issued them, ack/nack/partial/retry/"
            "dead-letter completeness and dedupe/cooldown "
            "violations are named from a closed vocabulary, "
            "and fixture-as-live claims are critical; no "
            "sender is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent under unkeyed sha256 -- not "
            "authenticity, not that any far side received "
            "anything, and never that the underlying "
            "audit findings are fixed"),
        "provenance": _awdawd_audit_prov(
            "hash-chain recomputation over caller-owned "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery receipts; receipt-only, "
            "no external send")}



# --- Transit audit-watch delivery audit-watch delivery --
# --- audit watch delivery audit watch ----------------------
# The PR #231 audit above audits one caller-owned audit-watch
# delivery audit-watch delivery audit-watch delivery chain;
# this successor watches that audit across
# polls, in the shape the delivery audit watch established:
# sealed hashed thresholds, caller-owned previous receipt
# hash-verified strict, nine named events over finding-code
# and count deltas, current audit supplied or derived by
# re-running the audit, verify re-derives, receipt-only
# delivery. MEM_READ pure read: no sender parameter is
# consulted, no socket opened, nothing persisted, no
# scheduler or external send claimed, and the endpoint GET
# is pure-read by construction. A fixture sender claimed
# live is critical every poll while present and never
# counted as live delivery; an ack never means the
# underlying audit findings are fixed.
AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS = AUDIT_WATCH_EVENTS
_AWDAWD_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "cooldown_suppressed",
    "quiet_suppressed", "partial_receipts", "dead_letters",
    "retry_pending", "retry_overdue", "fixture_receipts",
)
_AWDAWD_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
    "fixture_as_live_not_named",
})
_AWDAWD_AUDIT_WATCH_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt")
_AWDAWD_AUDIT_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_receipt")


def _awdawd_audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch"],
            "note": note}


def _awdawd_audit_finding_severity(code: str) -> str:
    if code in _AWDAWD_AUDIT_CRITICAL:
        return "critical"
    if code in _AWDAWD_AUDIT_INFO:
        return "info"
    return "major"


def _awdawd_audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _awdawd_audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified audit-watch delivery audit-watch delivery audit receipt into
    the comparable snapshot: finding codes with severities,
    severity/count totals, ack rate over handed-off rows,
    dead letters, fixture flag, chain head. Anything
    structurally unusable or inconsistent with the closed
    finding vocabulary is a named error, never repaired or
    defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (None, _AWDAWD_AUDIT_KIND):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _awdawd_audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    if any(c not in AWDAWD_DELIVERY_AUDIT_FINDINGS
           for c in codes):
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _awdawd_audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AWDAWD_AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AWDAWD_AUDIT_FIXTURE_CODES & set(codes)),
        "ack_claimed_fixed_named":
            "ack_claimed_fixed" in codes,
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _validate_awdawd_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape and internal
    consistency are still checked named before any
    comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch delivery audit "
                    "watch snapshot must be an object or "
                    "null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in AWDAWD_DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous snapshot finding_codes "
                    "outside the closed vocabulary "
                    "(refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AWDAWD_AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous snapshot counts unusable "
                    "(refused named)")
    if snapshot.get("dead_letters") != \
            counts.get("dead_letters", 0):
        return _bad("previous snapshot dead_letters "
                    "inconsistent with counts (refused "
                    "named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous snapshot ack_rate must be "
                    "0..1 or null (refused named)")
    denominator = counts.get("acked", 0) + \
        counts.get("received", 0) + \
        counts.get("handed_off", 0)
    expected_rate = (
        round(counts.get("acked", 0) / denominator, 6)
        if denominator else None)
    if rate != expected_rate:
        return _bad("previous snapshot ack_rate "
                    "inconsistent with counts (refused "
                    "named)")
    if snapshot.get("fixture_as_live_named") is not bool(
            _AWDAWD_AUDIT_FIXTURE_CODES & set(codes)):
        return _bad("previous snapshot fixture flag "
                    "inconsistent with finding codes "
                    "(refused named)")
    if snapshot.get("ack_claimed_fixed_named") is not (
            "ack_claimed_fixed" in codes):
        return _bad("previous snapshot ack-claimed-fixed "
                    "flag inconsistent with finding codes "
                    "(refused named; ack is never fixed)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous snapshot verdict outside "
                    "clean|attention|invalid (refused "
                    "named)")
    return None


def _parse_previous_awdawd_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch delivery audit-watch delivery audit watch result/receipt,
    or a whole audit-watch delivery audit result / bare
    audit receipt (baseline snapshot), dict or JSON string.
    Hash verification is strict: tampered caller state is
    refused named, never compared unverified."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch delivery audit "
            "watch receipt/result or an audit receipt/"
            "result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior watch receipt/result or a prior "
            "audit receipt/result"))
    kind = receipt.get("kind")
    if kind == _AWDAWD_AUDIT_WATCH_KIND or (
            "snapshot" in receipt
            and kind != _AWDAWD_AUDIT_KIND):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch delivery "
                        "audit watch receipt hash mismatch: "
                        "the receipt does not bind its "
                        "spec/previous/snapshot/events "
                        "(tampered or mismatched state "
                        "refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_awdawd_audit_snapshot(
                snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                None)
    snapshot, snap_name = _awdawd_audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, audit_watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    # Secret-shaped input is refused by path before any
    # comparison, event, digest, or receipt can carry a
    # credential; the value is never echoed.
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("audit_watch_result", audit_watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or "
                "receipt a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_awdawd_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _awdawd_audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = \
            _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                audit_watch_result, "", audit_cooldown_s,
                audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _awdawd_audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in \
            AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _awdawd_audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWD_AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live "
                            "delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            prev_fixture = bool(
                _AWDAWD_AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWD_AUDIT_FIXTURE_CODES
                         & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": _AWDAWD_AUDIT_WATCH_KIND,
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied watch receipt by re-deriving: its
    # hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Audit-watch delivery audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(
            AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent under unkeyed "
            "sha256 and unchanged at threshold — never "
            "authenticity, never that any far side "
            "received anything, never that the underlying "
            "audit findings are fixed, and no sender, "
            "socket, scheduler, or persistence is "
            "claimed"),
        "provenance": _awdawd_audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, MEM_READ, "
            "no external send")}



# --- Transit PR #241 audit-watch delivery seam -------
# Delivery seam for PR #241 audit-watch events (stacked
# on PR #241): hash-verified watch receipt, injected
# sender only (no built-in sender; endpoint encode-only
# named, delivery POST-only / verify GET pure-read),
# strict boolean authorization, channel allowlist
# telegram/whatsapp/http/file with masked targets,
# dedupe/cooldown via caller-owned prior_delivery,
# hash-chained ack/nack receipts, bounded retry via
# injected clock, partial/dead-letter named, fixture
# labelled never live, secret refusal no echo, proof
# encoded != handed_off != received != acked, ack never
# fixed. Unkeyed sha256 is consistency, not authenticity.
MAX_AWDAWDAWD_DELIVERY_COOLDOWN_S = \
    MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S
_AWDAWDAWD_DELIVERY_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_receipt")


def _awdawdawd_delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery"],
            "note": note}


def _parse_awdawdawd_delivery_input(value: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch_delivery_audit_watch_
    delivery_audit_watch_delivery_audit_watch_
    delivery_audit_watch result or
    its bare receipt, dict or JSON string. The receipt
    hash is verified exactly as the audit watch issues it
    (spec + previous_hash + snapshot + event_names); a
    tampered receipt is refused named and nothing is
    encoded from it. Events, when supplied, must match
    the hash-bound event_names in order; a bare receipt
    carries names only, detail absent named."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None, _bad(
            "audit_watch_result is required: a "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch "
            "result or its receipt")
    obj, error = _parse_audit_input(
        "audit_watch_result", value)
    if error:
        return None, None, error
    if not isinstance(obj, dict):
        return None, None, _bad(
            "audit_watch_result must be an object or JSON "
            "string carrying an audit-watch result/receipt")
    if obj.get("action") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch"):
        return None, None, _bad(
            "audit_watch_result action must be "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch "
            "(an earlier watch/audit/"
            "delivery result is not this audit-watch "
            "result; refused named)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "audit_watch_result carries no audit-watch "
            "receipt with a receipt_hash; delivery binds "
            "to the hash-verified receipt, never to "
            "unverified event text")
    if receipt.get("kind") not in (
            None, _AWDAWD_AUDIT_WATCH_KIND):
        return None, None, _bad(
            "audit_watch_result receipt kind must be "
            + _AWDAWD_AUDIT_WATCH_KIND + " (refused named)")
    if receipt.get("receipt_version") not in (None, 1):
        return None, None, _bad(
            "audit_watch_result receipt_version "
            "unsupported (refused named)")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "audit-watch receipt hash mismatch: the "
            "receipt does not bind its spec/previous/"
            "snapshot/events (tampered or mismatched "
            "receipt refused named; nothing encoded or "
            "sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names)
            <= len(AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)) or any(
            name not in AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS
            for name in event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must be 1.."
            f"{len(AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)} names from the "
            "audit-watch event vocabulary: "
            + ",".join(AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)
            + " (a verify-only receipt with no events "
            "has nothing to deliver, refused named)")
    if len(set(event_names)) != len(event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must not "
            "repeat entries (refused named)")
    snapshot = receipt.get("snapshot")
    if isinstance(snapshot, dict) and not snapshot.get(
            "rung_down_named"):
        snap_error = _validate_awdawd_audit_snapshot(snapshot)
        if snap_error:
            return None, None, snap_error
    elif snapshot is not None and not isinstance(
            snapshot, dict):
        return None, None, _bad(
            "audit-watch receipt snapshot must be an "
            "object or null (refused named)")
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance":
                       _awdawdawd_delivery_prov(
                           "event name from hash-verified "
                           "audit-watch receipt; detail "
                           "absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "audit_watch_result events must match the "
            "receipt event_names in order (events "
            "outside the hash-bound receipt are refused "
            "named)")
    return receipt, events, None


def _awdawdawd_delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "new_finding":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- new_finding: {codes}"
    if name == "finding_resolved":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- finding_resolved: {codes}"
    if name == "dead_letter_growth":
        return ("- dead_letter_growth: "
                f"{event.get('previous_dead_letters')}"
                f" -> {event.get('current_dead_letters')}"
                f" (delta {event.get('dead_letter_delta')})")
    if name == "ack_rate_drop":
        return ("- ack_rate_drop: "
                f"{event.get('previous_ack_rate')} -> "
                f"{event.get('current_ack_rate')} "
                "triggers "
                + ",".join(event.get("triggers_named")
                           or []))
    if name == "fixture_as_live":
        return ("- fixture_as_live: fixture/external "
                "claim flags present; never treated as "
                "live delivery")
    if name == "recovered":
        reasons = ",".join(
            event.get("reasons_named") or []) or \
            str(event.get("detail") or "")[:160]
        return f"- recovered: {reasons}"
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline":
        return ("- baseline: audit-watch baseline "
                f"verdict {event.get('current_verdict')}")
    if name == "no_change":
        return ("- no_change: verdict "
                f"{event.get('current_verdict')}")
    return f"- {name}"


def _render_awdawdawd_delivery(
        channel: str, receipt: dict, events: list,
        dedupe_key: str) -> str:
    """Plain-word rendering per channel, encoding only:
    proof level encoded, nothing sent. Caller-controlled
    text (spec label, finding codes, rung error) is
    escaped so it cannot forge lines or markup."""
    spec = receipt.get("spec") or {}
    label = _audit_escape(spec.get("label") or
                          "delivery audit watch delivery "
                          "audit watch delivery audit watch "
                          "delivery audit watch",
                          80)
    snapshot = receipt.get("snapshot") or {}
    if snapshot.get("rung_down_named"):
        snapshot = snapshot.get("carried_snapshot") or {}
    verdict = _audit_escape(
        snapshot.get("verdict") or "unknown", 40)
    lines = [_audit_escape(
        _awdawdawd_delivery_event_line(event), 400)
        for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery",
            "label": label, "verdict": verdict,
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "finding_codes":
                snapshot.get("finding_codes") or [],
            "dead_letters": snapshot.get("dead_letters"),
            "ack_rate": snapshot.get("ack_rate"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = (f"Delivery audit watch delivery audit "
             f"watch delivery audit watch delivery "
             f"audit watch: {label} "
             f"({verdict})")
    body = "\n".join(lines)
    footer = (f"audit-watch delivery audit-watch delivery audit-watch delivery audit-watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash: "
            f"{receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_awdawdawd_delivery(prior: Any) -> tuple:
    """({dedupe_key: issued_at_epoch_or_None},
    previous_delivery_hash, error). Caller-owned dedupe/
    cooldown/chain state for this seam only: a prior
    audit-watch-delivery result, its receipt, or a list
    of either (<=20), dict or JSON string. Each prior
    receipt hash is verified; a tampered prior, or a
    receipt from another seam (watch delivery, audit,
    audit watch), is refused named rather than trusted
    for dedupe. Only rows the sender seam accepted
    (handed_off or above) count as delivered: an
    encoded-only, suppressed, or nacked row must not
    suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return {}, None, None
    obj, error = _parse_audit_input("prior_delivery", prior)
    if error:
        return {}, None, error
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return {}, None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: dict = {}
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return {}, None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return {}, None, _bad(
                "prior_delivery entry carries no "
                "audit-watch-delivery receipt_hash "
                "(unverified dedupe state refused named)")
        if receipt.get("kind") not in (
                None, _AWDAWDAWD_DELIVERY_KIND):
            return {}, None, _bad(
                "prior_delivery receipt kind must be "
                + _AWDAWDAWD_DELIVERY_KIND
                + " (a receipt from another seam does "
                "not dedupe this one; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return {}, None, _bad(
                "prior audit-watch-delivery receipt hash "
                "mismatch (tampered dedupe/cooldown/"
                "chain state refused named)")
        previous_hash = receipt["receipt_hash"]
        issued = receipt.get("issued_at_epoch")
        if isinstance(issued, bool) or not isinstance(
                issued, (int, float)) or not math.isfinite(
                issued):
            issued = None
        keys = list(receipt.get("delivered_dedupe_keys")
                    or [])
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                keys.append(row["dedupe_key"])
        for key in keys:
            if isinstance(key, str) and (
                    key not in delivered
                    or (issued is not None and (
                        delivered[key] is None
                        or issued > delivered[key]))):
                delivered[key] = issued
    return delivered, previous_hash, None


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        audit_watch_result: Any, authorize: Any,
        channels: Any, targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        delivery_cooldown_s: Any, prior_delivery: Any,
        sender: Callable | None, clock: Callable | None,
        now: float, delivery_receipt: Any = "") -> dict[str, Any]:
    # Verify-only (GET pure-read): a supplied delivery
    # receipt is hash-recomputed and shape-checked; no
    # sender is consulted and nothing is encoded or sent.
    if delivery_receipt not in (None, "") and \
            audit_watch_result in (None, ""):
        secret = _secret_shaped(delivery_receipt,
                                "delivery_receipt")
        if secret:
            return _bad(
                "secret-shaped payload refused named at "
                f"{secret}; verify refuses to echo a "
                "credential (nothing verified or sent)")
        obj, parse_error = _parse_audit_input(
            "delivery_receipt", delivery_receipt)
        if parse_error:
            return parse_error
        receipt_obj = obj.get("receipt") if isinstance(
            obj, dict) and isinstance(
            obj.get("receipt"), dict) else obj
        if not isinstance(receipt_obj, dict) or not \
                receipt_obj.get("receipt_hash"):
            return _bad(
                "delivery_receipt carries no receipt_hash "
                "(verify refused named)")
        if receipt_obj.get("kind") not in (
                None, _AWDAWDAWD_DELIVERY_KIND):
            return _bad(
                "delivery_receipt kind must be "
                + _AWDAWDAWD_DELIVERY_KIND
                + " (a receipt from another seam does not "
                "verify here; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt_obj.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt_obj.get("event_names"),
            "channel_receipt_hashes":
                receipt_obj.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt_obj.get("suppressed_event_names"),
            "authorized": receipt_obj.get("authorized")})
        verified = expected == receipt_obj["receipt_hash"]
        return {
            "ok": True,
            "action": "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            "verification": {
                "delivery_receipt_hash_verified": verified,
                "verify_pure_read_named": True,
                "sender_called_named": False,
                "supplied_receipt_hash":
                    receipt_obj.get("receipt_hash")},
            "delivery_state": receipt_obj.get(
                "delivery_state"),
            "external_send_claimed": False,
            "live_delivery_claimed": False,
            "ack_means_fixed_named": False,
            "provenance": _awdawdawd_delivery_prov(
                "verify-only hash recomputation over a "
                "caller-owned delivery receipt; GET "
                "pure-read, no sender, no external send")}
    # Strict authorization, exactly as the watch delivery
    # seam: only boolean True authorizes a handoff.
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean "
            f"(true/false); got {authorize!r} (refused "
            "named, nothing encoded or sent)")
    receipt, events, error = \
        _parse_awdawdawd_delivery_input(
            audit_watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(
        targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt,
                   1, MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused "
            "named; the retry budget is not silently "
            "extended)")
    cooldown_s = _int(
        "delivery_cooldown_s", delivery_cooldown_s, 0,
        MAX_AWDAWDAWD_DELIVERY_COOLDOWN_S)
    if isinstance(cooldown_s, dict):
        return cooldown_s
    quiet = _parse_csv_list("quiet_events", quiet_events,
                            40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; "
            "vocabulary: " + ",".join(AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS))
    # The shared default quiet set is no_change; for the
    # audit watch a baseline is also not an alert, so the
    # default expands to baseline+no_change, named --
    # unless the caller explicitly selected baseline in
    # deliver_events, which is an explicit override.
    default_quiet_expanded = (
        quiet == ["no_change"]
        and "baseline" not in selected)
    if default_quiet_expanded:
        quiet = ["baseline", "no_change"]
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_awdawdawd_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped refusal before any encoding is handed
    # anywhere; the refusal names the path, never value.
    for label, payload in (
            ("audit_watch_result", receipt),
            ("audit_watch_events", events),
            ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the "
                "audit-watch payload, targets, or "
                "rendered text (nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable "
                        "returning epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return "
                        "finite epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or "
                    "None")
    sender_kind = None
    fixture_sender = False
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
        if _secret_shaped(sender_kind, "sender_kind"):
            sender_kind = "injected_sender_redacted_named"
        fixture_sender = "fixture" in sender_kind.lower()
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    deliverable_names = [event["event"]
                         for event in deliverable]
    suppressed_names = [name for name in event_names
                        if name not in deliverable_names]
    fixture_as_live = "fixture_as_live" in event_names
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "dead_letter_named": False,
            "fixture_sender_named": fixture_sender,
            "provenance": _awdawdawd_delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        prior_issued = delivered_keys.get(dedupe_key)
        already = dedupe_key in delivered_keys
        redelivery = bool(
            already and cooldown_s > 0
            and prior_issued is not None
            and clock_now - prior_issued >= cooldown_s)
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = \
                suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif already and not redelivery and \
                cooldown_s > 0 and prior_issued is not None:
            row["status"] = "cooldown_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_s_named"] = cooldown_s
            row["prior_issued_at_epoch_named"] = \
                prior_issued
            row["retry_after_epoch"] = \
                prior_issued + cooldown_s
            row["prior_issued_in_future_named"] = \
                prior_issued > clock_now
        elif already and not redelivery:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_disabled_named"] = \
                cooldown_s == 0
            row["prior_issued_at_epoch_named"] = \
                prior_issued
        else:
            if redelivery:
                row["redelivery_after_cooldown_named"] = \
                    True
                row["cooldown_s_named"] = cooldown_s
                row["prior_issued_at_epoch_named"] = \
                    prior_issued
            payload = _render_awdawdawd_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload,
                                   "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload "
                    f"refused named at {found} (nothing "
                    "sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["dead_letter_named"] = True
                row["dead_letter_reason_named"] = \
                    "payload_too_large_named"
            elif not authorize:
                row["status"] = \
                    "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error":
                            "sender_exception_named: "
                            f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or ""
                        ).lower() not in (
                        set(_DELIVERY_SENDER_STATUSES)
                        | {"nack", "rejected", "failed"}):
                    answer = {
                        "status": "nack",
                        "error":
                            "invalid_sender_response_named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    provider_id = str(
                        answer["provider_id"])[:120]
                    row["provider_id_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            provider_id, "provider_id")
                        else provider_id)
                if sender_status in \
                        _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = \
                        f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    sender_error = str(
                        answer.get("error")
                        or "nack without error named"
                        )[:200]
                    row["sender_error_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            sender_error, "sender_error")
                        else sender_error)
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and \
                            attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan "
                                    "only; no scheduler "
                                    "runs it and no "
                                    "sleep happens here "
                                    "— the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = \
                            True
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "retries_exhausted_named"
                    else:
                        row["retryable_named"] = False
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "non_retryable_nack_named"
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    dead = [row for row in rows if row["dead_letter_named"]]
    suppressed_rows = [row for row in rows if row[
        "status"] in ("suppressed_quiet_named",
                      "duplicate_suppressed_named",
                      "cooldown_suppressed_named")]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif dead and len(dead) == len(rows):
        delivery_state = "dead_letter_named"
    elif suppressed_rows and len(suppressed_rows) == \
            len(rows):
        delivery_state = (
            "cooldown_suppressed_named" if any(
                row["status"]
                == "cooldown_suppressed_named"
                for row in rows)
            else "duplicate_suppressed_named")
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = \
            "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": _AWDAWDAWD_DELIVERY_KIND,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash":
            previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "delivery_state": delivery_state,
        "cooldown_s": cooldown_s,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "dead_letter_named": bool(dead),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_kind_named": sender_kind,
        "fixture_sender_labelled_named":
            fixture_sender,
        "fixture_never_live_named": bool(
            fixture_sender or fixture_as_live),
        "fixture_as_live_named": fixture_as_live,
        "ack_means_fixed_named": False,
        "built_in_sender_named": False,
        "encode_only_without_injected_sender_named":
            sender is None,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != "
            "acked; a level is claimed only from the "
            "injected sender's own answer, and even "
            "acked is the sender's report, not this "
            "organ observing the far side; a fixture "
            "sender's ack is labelled fixture and is "
            "never live delivery"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(
            suppressed_names),
        "quiet_events_named": quiet,
        "default_quiet_expanded_named":
            default_quiet_expanded,
        "cooldown_s_named": cooldown_s,
        "cooldown_disabled_named": cooldown_s == 0,
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders "
            "and hash-binds PR #241 audit-watch events and "
            "hands envelopes to a caller-injected "
            "sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender (the HTTP "
            "endpoint injects none, so endpoint proof "
            "is encode-only named, delivery is "
            "POST-only and verify is GET pure-read), runs no scheduler, persists no "
            "dedupe/cooldown/chain state (the caller "
            "passes prior_delivery back), and claims "
            "no external or live delivery"),
        "provenance": _awdawdawd_delivery_prov(
            "hash-verified PR #241 audit-watch receipt encoded "
            "per allowlisted channel; handoff via "
            "injected sender seam only")}



# --- Transit PR #257 audit-watch delivery audit (read-only) --
# Read-only audit over caller-owned PR #257 audit-watch
# delivery results/receipts (the PR #257 seam, stacked on
# PR #241): delivery, channel, and dedupe hash
# recomputation exactly as that seam issued them,
# ack/nack/partial/retry/dead-letter completeness,
# dedupe/cooldown violations, fixture-as-live and
# ack-as-fixed critical, secret-echo refusal, closed
# finding vocabulary, hash receipt + verify, escaped
# digest. No sender is called, no socket opened, nothing
# persisted: MEM_READ, and the HTTP endpoint shape is a
# pure read. Even a clean verdict proves only internal
# consistency of caller-owned receipts under unkeyed
# sha256 -- not authenticity, not far-side receipt, and
# never that the underlying audit findings are fixed.
AWDAWDAWD_DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_hash_missing",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "built_in_sender_claimed",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "dead_letter_flag_mismatch",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "cooldown_row_mismatch",
    "redelivery_not_justified",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_labelling_mismatch",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
)
_AWDAWDAWD_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "built_in_sender_claimed",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AWDAWDAWD_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
_AWDAWDAWD_AUDIT_ENCODED_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "cooldown_suppressed_named", "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _awdawdawd_audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_"
                      "watch_delivery_audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit"],
            "note": note}


def _awdawdawd_delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        audit_watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "audit_watch_result", audit_watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: PR #257 "
            "audit-watch delivery result(s)/"
            "receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: paths only,
    # never values, in findings, digest, or receipt.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("audit_watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in AWDAWDAWD_DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical"
                    if code in _AWDAWDAWD_AUDIT_CRITICAL
                    else "info" if code in _AWDAWDAWD_AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional audit-watch receipt cross-binding, lenient: a
    # tampered audit-watch receipt is a finding, not a
    # refusal, because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("audit_watch_receipt_hash_missing",
                 detail="audit_watch_result carries no "
                        "receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("audit_watch_receipt_hash_mismatch",
                     detail="audit-watch receipt does not "
                            "bind spec/previous/snapshot/"
                            "events")
    # Prior chain context for this seam only, lenient: its
    # delivered dedupe keys and head anchor the audited
    # chain; foreign-seam or tampered priors are flagged,
    # never trusted silently.
    prior_delivered: dict[str, Any] = {}
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if prior_receipt.get("kind") not in (
                    None, _AWDAWDAWD_DELIVERY_KIND):
                flag("prior_receipt_kind_mismatch",
                     detail="prior receipt is from another "
                            "seam and does not dedupe this one")
            if _awdawdawd_delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior PR #257 audit-watch delivery "
                            "receipt hash does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            issued_prior = prior_receipt.get("issued_at_epoch")
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get("dedupe_key"):
                        prior_delivered[row["dedupe_key"]] = \
                            issued_prior
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.setdefault(key, issued_prior)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "cooldown_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0, "fixture_receipts": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _awdawdawd_delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from audit-watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None, _AWDAWDAWD_DELIVERY_KIND):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"):
            flag("audit_watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash") != watch_hash:
            flag("audit_watch_receipt_mismatch", index,
                 detail="delivery binds a different "
                        "audit-watch receipt than supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim and fixture labelling: this organ never
        # claims external or live delivery, a scheduler,
        # persistence, or a built-in sender; a fixture
        # sender behind such a claim is fixture-as-live.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        fixture_sender = "fixture" in sender_kind.lower() \
            or item.get("fixture_sender_labelled_named") \
            is True
        if fixture_sender:
            counts["fixture_receipts"] += 1
            if item.get("fixture_sender_labelled_named") \
                    is not True or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_labelling_mismatch", index,
                     detail="fixture sender not labelled "
                            "fixture/never-live")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if fixture_sender:
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim; fixture is "
                            "never live")
        if item.get("built_in_sender_named") is True:
            flag("built_in_sender_claimed", index,
                 detail="seam has no built-in sender")
        if rows_present and item.get(
                "ack_means_fixed_named") is not False:
            flag("ack_claimed_fixed", index,
                 detail="ack_means_fixed_named is not "
                        "false; an ack never means the "
                        "underlying findings are fixed")
        if "fixture_as_live" in event_names and rows_present:
            if item.get("fixture_as_live_named") is not True \
                    or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_as_live_not_named", index,
                     detail="fixture_as_live event delivered "
                            "without never-live naming")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        dead_channels: list = []
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AWDAWDAWD_AUDIT_ENCODED_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "receipt_hash": receipt.get(
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named",
                          "cooldown_suppressed_named"):
                counts[{"duplicate_suppressed_named":
                        "duplicate_suppressed",
                        "cooldown_suppressed_named":
                        "cooldown_suppressed"}.get(
                            status, "quiet_suppressed")] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status in ("duplicate_suppressed_named",
                              "cooldown_suppressed_named") \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
                if status == "cooldown_suppressed_named":
                    prior_issued = row.get(
                        "prior_issued_at_epoch_named")
                    cooldown_named = row.get("cooldown_s_named")
                    retry_after = row.get("retry_after_epoch")
                    if not isinstance(
                            prior_issued, (int, float)) \
                            or not isinstance(
                                cooldown_named, (int, float)) \
                            or not isinstance(
                                retry_after, (int, float)) \
                            or abs(retry_after - (
                                prior_issued
                                + cooldown_named)) > 1:
                        flag("cooldown_row_mismatch", index,
                             channel,
                             "retry_after != prior_issued "
                             "+ cooldown")
            if row.get("redelivery_after_cooldown_named") \
                    is True:
                prior_issued = row.get(
                    "prior_issued_at_epoch_named")
                cooldown_named = row.get("cooldown_s_named")
                if dedupe_key not in prior_delivered \
                        or not isinstance(
                            prior_issued, (int, float)) \
                        or not isinstance(
                            cooldown_named, (int, float)) \
                        or issued is None \
                        or issued - prior_issued \
                        < cooldown_named:
                    flag("redelivery_not_justified", index,
                         channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness.
            row_dead = row.get("dead_letter_named") is True
            if status == "payload_too_large_named" \
                    and not row_dead:
                flag("dead_letter_flag_mismatch", index,
                     channel,
                     "over-cap payload not dead-lettered")
            if row_dead:
                dead_channels.append(channel)
                counts["dead_letters"] += 1
                dead_letters.append({
                    "receipt_index": index,
                    "channel": _audit_escape(channel, 40),
                    "dedupe_key": dedupe_key,
                    "attempt": attempt,
                    "reason_named": _audit_escape(
                        row.get("dead_letter_reason_named")
                        or "dead_letter_named"),
                    "disposition_named":
                        "dead_letter_unresolved_"
                        "operator_action_required"})
                flag("dead_letter_named_unresolved",
                     index, channel)
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if (exhausted or row.get(
                        "retryable_named") is False) \
                        and not row_dead:
                    flag("dead_letter_flag_mismatch", index,
                         channel,
                         "terminal nack not dead-lettered")
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                redelivery = row.get(
                    "redelivery_after_cooldown_named") is True
                if dedupe_key in prior_delivered \
                        and not redelivery:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe \
                        and not redelivery:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            if sorted(receipt.get(
                    "dead_letter_channel_names") or []) \
                    != sorted(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="receipt dead-letter channels "
                            "do not match rows")
            if item.get("dead_letter_named") is not None \
                    and bool(item.get("dead_letter_named")) \
                    != bool(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="result dead-letter flag does "
                            "not match rows")
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            suppressed_rows = [
                row for row in rows
                if isinstance(row, dict) and row.get(
                    "status") in (
                    "suppressed_quiet_named",
                    "duplicate_suppressed_named",
                    "cooldown_suppressed_named")]
            if not event_names:
                expected_states = {"suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif dead_channels and len(dead_channels) \
                    == len(rows):
                expected_states = {"dead_letter_named"}
            elif suppressed_rows and len(suppressed_rows) \
                    == len(rows):
                expected_states = {
                    "cooldown_suppressed_named",
                    "duplicate_suppressed_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "receipt_hash": supplied.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Audit-watch delivery audit-watch delivery "
        f"audit-watch delivery audit-watch delivery "
        f"audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']} "
        f"partial={counts['partial_receipts']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; ack is not "
          "fixed; fixture is never live; receipt-only, "
          "no external send claimed.", 800)
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(AWDAWDAWD_DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned PR #257 "
            "audit-watch delivery receipts: chain/channel/dedupe hashes "
            "are recomputed exactly as the delivery seam "
            "issued them, ack/nack/partial/retry/"
            "dead-letter completeness and dedupe/cooldown "
            "violations are named from a closed vocabulary, "
            "and fixture-as-live claims are critical; no "
            "sender is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent under unkeyed sha256 -- not "
            "authenticity, not that any far side received "
            "anything, and never that the underlying "
            "audit findings are fixed"),
        "provenance": _awdawdawd_audit_prov(
            "hash-chain recomputation over caller-owned "
            "PR #257 audit-watch delivery receipts; "
            "receipt-only, "
            "no external send")}


# --- Transit PR #271 audit-watch delivery audit watch --
# Audit watch over PR #271 audit receipts (stacked on
# PR #271): sealed hashed thresholds, caller-owned
# previous receipt hash-verified strict, nine closed
# events over finding-code and count deltas, current
# audit supplied or derived by re-running the PR #271
# audit, below-threshold verdict/chain/receipt-count
# movement named, verify re-derives, receipt-only.
# MEM_READ pure read: no sender consulted, no socket,
# nothing persisted, no scheduler or external send
# claimed, endpoint GET pure-read. Fixture claimed live
# is critical every poll and never live; ack never
# means the underlying findings are fixed. Unkeyed
# sha256 is consistency, not authenticity.
AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS = AUDIT_WATCH_EVENTS
_AWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "cooldown_suppressed",
    "quiet_suppressed", "partial_receipts", "dead_letters",
    "retry_pending", "retry_overdue", "fixture_receipts",
)
_AWDAWDAWD_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
    "fixture_as_live_not_named",
})
_AWDAWDAWD_AUDIT_WATCH_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_receipt")
_AWDAWDAWD_AUDIT_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_receipt")


def _awdawdawd_audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch"],
            "note": note}


def _awdawdawd_audit_finding_severity(code: str) -> str:
    if code in _AWDAWDAWD_AUDIT_CRITICAL:
        return "critical"
    if code in _AWDAWDAWD_AUDIT_INFO:
        return "info"
    return "major"


def _awdawdawd_audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _awdawdawd_audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified PR #271 audit receipt into
    the comparable snapshot: finding codes with severities,
    severity/count totals, ack rate over handed-off rows,
    dead letters, fixture flag, chain head. Anything
    structurally unusable or inconsistent with the closed
    finding vocabulary is a named error, never repaired or
    defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (None, _AWDAWDAWD_AUDIT_KIND):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _awdawdawd_audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    if any(c not in AWDAWDAWD_DELIVERY_AUDIT_FINDINGS
           for c in codes):
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _awdawdawd_audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AWDAWDAWD_AUDIT_FIXTURE_CODES & set(codes)),
        "ack_claimed_fixed_named":
            "ack_claimed_fixed" in codes,
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _validate_awdawdawd_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape and internal
    consistency are still checked named before any
    comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch delivery audit "
                    "watch snapshot must be an object or "
                    "null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in AWDAWDAWD_DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous snapshot finding_codes "
                    "outside the closed vocabulary "
                    "(refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous snapshot counts unusable "
                    "(refused named)")
    if snapshot.get("dead_letters") != \
            counts.get("dead_letters", 0):
        return _bad("previous snapshot dead_letters "
                    "inconsistent with counts (refused "
                    "named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous snapshot ack_rate must be "
                    "0..1 or null (refused named)")
    denominator = counts.get("acked", 0) + \
        counts.get("received", 0) + \
        counts.get("handed_off", 0)
    expected_rate = (
        round(counts.get("acked", 0) / denominator, 6)
        if denominator else None)
    if rate != expected_rate:
        return _bad("previous snapshot ack_rate "
                    "inconsistent with counts (refused "
                    "named)")
    if snapshot.get("fixture_as_live_named") is not bool(
            _AWDAWDAWD_AUDIT_FIXTURE_CODES & set(codes)):
        return _bad("previous snapshot fixture flag "
                    "inconsistent with finding codes "
                    "(refused named)")
    if snapshot.get("ack_claimed_fixed_named") is not (
            "ack_claimed_fixed" in codes):
        return _bad("previous snapshot ack-claimed-fixed "
                    "flag inconsistent with finding codes "
                    "(refused named; ack is never fixed)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous snapshot verdict outside "
                    "clean|attention|invalid (refused "
                    "named)")
    return None


def _parse_previous_awdawdawd_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch delivery audit-watch delivery audit watch result/receipt,
    or a whole audit-watch delivery audit result / bare
    audit receipt (baseline snapshot), dict or JSON string.
    Hash verification is strict: tampered caller state is
    refused named, never compared unverified."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch delivery audit "
            "watch receipt/result or an audit receipt/"
            "result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior watch receipt/result or a prior "
            "audit receipt/result"))
    kind = receipt.get("kind")
    if kind == _AWDAWDAWD_AUDIT_WATCH_KIND or (
            "snapshot" in receipt
            and kind != _AWDAWDAWD_AUDIT_KIND):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch delivery "
                        "audit watch receipt hash mismatch: "
                        "the receipt does not bind its "
                        "spec/previous/snapshot/events "
                        "(tampered or mismatched state "
                        "refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_awdawdawd_audit_snapshot(
                snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                None)
    snapshot, snap_name = _awdawdawd_audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, audit_watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    # Secret-shaped input is refused by path before any
    # comparison, event, digest, or receipt can carry a
    # credential; the value is never echoed.
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("audit_watch_result", audit_watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or "
                "receipt a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_awdawdawd_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _awdawdawd_audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = \
            _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                audit_watch_result, "", audit_cooldown_s,
                audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _awdawdawd_audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in \
            AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _awdawdawd_audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None,
             "verdict_transition_named": None,
             "chain_head_changed_named": None,
             "receipt_count_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWDAWD_AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live "
                            "delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            below["verdict_transition_named"] = (
                None if prev_snapshot.get("verdict")
                == current.get("verdict") else
                str(prev_snapshot.get("verdict")) + "->"
                + str(current.get("verdict")))
            below["chain_head_changed_named"] = (
                prev_snapshot.get("chain_head_hash")
                != current.get("chain_head_hash"))
            below["receipt_count_delta_named"] = (
                (current.get("counts") or {}).get(
                    "receipts", 0)
                - (prev_snapshot.get("counts") or {}).get(
                    "receipts", 0))
            prev_fixture = bool(
                _AWDAWDAWD_AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWDAWD_AUDIT_FIXTURE_CODES
                         & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": _AWDAWDAWD_AUDIT_WATCH_KIND,
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied watch receipt by re-deriving: its
    # hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Audit-watch delivery audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(
            AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent under unkeyed "
            "sha256 and unchanged at threshold — never "
            "authenticity, never that any far side "
            "received anything, never that the underlying "
            "audit findings are fixed, and no sender, "
            "socket, scheduler, or persistence is "
            "claimed"),
        "provenance": _awdawdawd_audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, MEM_READ, "
            "no external send")}


# --- Transit PR #287 audit-watch delivery seam -------
# Delivery seam for PR #287 audit-watch events (stacked
# on PR #287): hash-verified watch receipt (tamper
# refused, sender not called), injected sender only (no
# built-in sender; endpoint encode-only named
# sender_not_injected/rung_down, delivery POST-only /
# verify GET pure-read), strict boolean authorization
# (authorize is True), channel allowlist
# telegram/whatsapp/http/file with masked/hashed
# targets, dedupe/cooldown via caller-owned
# prior_delivery without sender call, hash-chained
# ack/nack/partial receipts, bounded retry via injected
# clock, dead-letter named, fixture labelled never
# live, secret refusal no echo, proof encoded !=
# handed_off != received != acked, ack never fixed,
# below-threshold movement carried by name, verify
# re-derives refusing forged authority. Unkeyed sha256
# is consistency, not authenticity.
MAX_AWDAWDAWDAWD_DELIVERY_COOLDOWN_S = \
    MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S
_AWDAWDAWDAWD_DELIVERY_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_receipt")


def _awdawdawdawd_delivery_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery"],
            "note": note}


def _parse_awdawdawdawd_delivery_input(value: Any) -> tuple:
    """(receipt, events, error). Accepts a whole
    transit_reroute_watch_delivery_audit_watch_
    delivery_audit_watch_delivery_audit_watch_
    delivery_audit_watch_delivery_audit_watch result or
    its bare receipt, dict or JSON string. The receipt
    hash is verified exactly as the audit watch issues it
    (spec + previous_hash + snapshot + event_names); a
    tampered receipt is refused named and nothing is
    encoded from it. Events, when supplied, must match
    the hash-bound event_names in order; a bare receipt
    carries names only, detail absent named."""
    if value is None or (isinstance(value, str)
                         and not value.strip()):
        return None, None, _bad(
            "audit_watch_result is required: a "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch "
            "result or its receipt")
    obj, error = _parse_audit_input(
        "audit_watch_result", value)
    if error:
        return None, None, error
    if not isinstance(obj, dict):
        return None, None, _bad(
            "audit_watch_result must be an object or JSON "
            "string carrying an audit-watch result/receipt")
    if obj.get("action") not in (
            None,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch"):
        return None, None, _bad(
            "audit_watch_result action must be "
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch "
            "(an earlier watch/audit/"
            "delivery result is not this audit-watch "
            "result; refused named)")
    receipt = obj.get("receipt") if isinstance(
        obj.get("receipt"), dict) else obj
    if not isinstance(receipt, dict) or not receipt.get(
            "receipt_hash"):
        return None, None, _bad(
            "audit_watch_result carries no audit-watch "
            "receipt with a receipt_hash; delivery binds "
            "to the hash-verified receipt, never to "
            "unverified event text")
    if receipt.get("kind") not in (
            None, _AWDAWDAWD_AUDIT_WATCH_KIND):
        return None, None, _bad(
            "audit_watch_result receipt kind must be "
            + _AWDAWDAWD_AUDIT_WATCH_KIND + " (refused named)")
    if receipt.get("receipt_version") not in (None, 1):
        return None, None, _bad(
            "audit_watch_result receipt_version "
            "unsupported (refused named)")
    expected = _canonical_hash({
        "spec": receipt.get("spec"),
        "previous_hash": receipt.get("previous_hash"),
        "snapshot": receipt.get("snapshot"),
        "event_names": receipt.get("event_names")})
    if expected != receipt["receipt_hash"]:
        return None, None, _bad(
            "audit-watch receipt hash mismatch: the "
            "receipt does not bind its spec/previous/"
            "snapshot/events (tampered or mismatched "
            "receipt refused named; nothing encoded or "
            "sent)")
    event_names = receipt.get("event_names")
    if not isinstance(event_names, list) or not (
            1 <= len(event_names)
            <= len(AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)) or any(
            name not in AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS
            for name in event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must be 1.."
            f"{len(AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)} names from the "
            "audit-watch event vocabulary: "
            + ",".join(AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS)
            + " (a verify-only receipt with no events "
            "has nothing to deliver, refused named)")
    if len(set(event_names)) != len(event_names):
        return None, None, _bad(
            "audit-watch receipt event_names must not "
            "repeat entries (refused named)")
    snapshot = receipt.get("snapshot")
    if isinstance(snapshot, dict) and not snapshot.get(
            "rung_down_named"):
        snap_error = _validate_awdawdawd_audit_snapshot(snapshot)
        if snap_error:
            return None, None, snap_error
    elif snapshot is not None and not isinstance(
            snapshot, dict):
        return None, None, _bad(
            "audit-watch receipt snapshot must be an "
            "object or null (refused named)")
    events = obj.get("events")
    if events is None:
        events = [{"event": name,
                   "detail_absent_named": True,
                   "provenance":
                       _awdawdawdawd_delivery_prov(
                           "event name from hash-verified "
                           "audit-watch receipt; detail "
                           "absent named")}
                  for name in event_names]
    if not isinstance(events, list) or len(events) != len(
            event_names) or any(
            not isinstance(event, dict)
            or event.get("event") != name
            for event, name in zip(events, event_names)):
        return None, None, _bad(
            "audit_watch_result events must match the "
            "receipt event_names in order (events "
            "outside the hash-bound receipt are refused "
            "named)")
    return receipt, events, None


def _awdawdawdawd_delivery_event_line(event: dict) -> str:
    name = event.get("event")
    if event.get("detail_absent_named"):
        return f"- {name} (detail absent named)"
    if name == "new_finding":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- new_finding: {codes}"
    if name == "finding_resolved":
        codes = ",".join(
            str(c)[:80] for c in
            event.get("finding_codes") or [])[:300]
        return f"- finding_resolved: {codes}"
    if name == "dead_letter_growth":
        return ("- dead_letter_growth: "
                f"{event.get('previous_dead_letters')}"
                f" -> {event.get('current_dead_letters')}"
                f" (delta {event.get('dead_letter_delta')})")
    if name == "ack_rate_drop":
        return ("- ack_rate_drop: "
                f"{event.get('previous_ack_rate')} -> "
                f"{event.get('current_ack_rate')} "
                "triggers "
                + ",".join(event.get("triggers_named")
                           or []))
    if name == "fixture_as_live":
        return ("- fixture_as_live: fixture/external "
                "claim flags present; never treated as "
                "live delivery")
    if name == "recovered":
        reasons = ",".join(
            event.get("reasons_named") or []) or \
            str(event.get("detail") or "")[:160]
        return f"- recovered: {reasons}"
    if name == "rung_down":
        return ("- rung_down: "
                + str(event.get("error") or "")[:200]
                + " (comparison not claimed)")
    if name == "baseline":
        return ("- baseline: audit-watch baseline "
                f"verdict {event.get('current_verdict')}")
    if name == "no_change":
        return ("- no_change: verdict "
                f"{event.get('current_verdict')}")
    return f"- {name}"


def _render_awdawdawdawd_delivery(
        channel: str, receipt: dict, events: list,
        dedupe_key: str) -> str:
    """Plain-word rendering per channel, encoding only:
    proof level encoded, nothing sent. Caller-controlled
    text (spec label, finding codes, rung error) is
    escaped so it cannot forge lines or markup."""
    spec = receipt.get("spec") or {}
    label = _audit_escape(spec.get("label") or
                          "delivery audit watch delivery "
                          "audit watch delivery audit watch "
                          "delivery audit watch delivery "
                          "audit watch",
                          80)
    snapshot = receipt.get("snapshot") or {}
    if snapshot.get("rung_down_named"):
        snapshot = snapshot.get("carried_snapshot") or {}
    verdict = _audit_escape(
        snapshot.get("verdict") or "unknown", 40)
    lines = [_audit_escape(
        _awdawdawdawd_delivery_event_line(event), 400)
        for event in events]
    short_hash = str(receipt.get("receipt_hash"))[:12]
    if channel == "http":
        return json.dumps({
            "kind":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery",
            "label": label, "verdict": verdict,
            "event_names": [event["event"]
                            for event in events],
            "events": lines,
            "finding_codes":
                snapshot.get("finding_codes") or [],
            "dead_letters": snapshot.get("dead_letters"),
            "ack_rate": snapshot.get("ack_rate"),
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "dedupe_key": dedupe_key,
        }, sort_keys=True, ensure_ascii=False)
    title = (f"Delivery audit watch delivery audit "
             f"watch delivery audit watch delivery "
             f"audit watch delivery audit watch: "
             f"{label} "
             f"({verdict})")
    body = "\n".join(lines)
    footer = (f"audit-watch delivery audit-watch delivery audit-watch delivery audit-watch delivery audit-watch receipt {short_hash}… "
              f"dedupe {dedupe_key[:12]}…")
    if channel == "telegram":
        return f"*{title}*\n{body}\n{footer}"
    if channel == "whatsapp":
        return f"{title}\n{body}\n{footer}"
    return (f"# {title}\n"
            f"audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash: "
            f"{receipt['receipt_hash']}\n"
            f"dedupe_key: {dedupe_key}\n\n{body}\n")


def _parse_prior_awdawdawdawd_delivery(prior: Any) -> tuple:
    """({dedupe_key: issued_at_epoch_or_None},
    previous_delivery_hash, error). Caller-owned dedupe/
    cooldown/chain state for this seam only: a prior
    audit-watch-delivery result, its receipt, or a list
    of either (<=20), dict or JSON string. Each prior
    receipt hash is verified; a tampered prior, or a
    receipt from another seam (watch delivery, audit,
    audit watch), is refused named rather than trusted
    for dedupe. Only rows the sender seam accepted
    (handed_off or above) count as delivered: an
    encoded-only, suppressed, or nacked row must not
    suppress a real retry."""
    if prior is None or (isinstance(prior, str)
                         and not prior.strip()):
        return {}, None, None
    obj, error = _parse_audit_input("prior_delivery", prior)
    if error:
        return {}, None, error
    items = obj if isinstance(obj, list) else [obj]
    if not 1 <= len(items) <= MAX_DELIVERY_PRIOR_RECEIPTS:
        return {}, None, _bad(
            "prior_delivery must carry 1.."
            f"{MAX_DELIVERY_PRIOR_RECEIPTS} receipts "
            "(refused, not truncated)")
    delivered: dict = {}
    previous_hash = None
    for item in items:
        if not isinstance(item, dict):
            return {}, None, _bad(
                "prior_delivery entries must be objects")
        receipt = item.get("receipt") if isinstance(
            item.get("receipt"), dict) else item
        if not receipt.get("receipt_hash"):
            return {}, None, _bad(
                "prior_delivery entry carries no "
                "audit-watch-delivery receipt_hash "
                "(unverified dedupe state refused named)")
        if receipt.get("kind") not in (
                None, _AWDAWDAWDAWD_DELIVERY_KIND):
            return {}, None, _bad(
                "prior_delivery receipt kind must be "
                + _AWDAWDAWDAWD_DELIVERY_KIND
                + " (a receipt from another seam does "
                "not dedupe this one; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt.get("event_names"),
            "channel_receipt_hashes":
                receipt.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt.get("suppressed_event_names"),
            "authorized": receipt.get("authorized")})
        if expected != receipt["receipt_hash"]:
            return {}, None, _bad(
                "prior audit-watch-delivery receipt hash "
                "mismatch (tampered dedupe/cooldown/"
                "chain state refused named)")
        previous_hash = receipt["receipt_hash"]
        issued = receipt.get("issued_at_epoch")
        if isinstance(issued, bool) or not isinstance(
                issued, (int, float)) or not math.isfinite(
                issued):
            issued = None
        keys = list(receipt.get("delivered_dedupe_keys")
                    or [])
        for row in item.get("channels") or []:
            if isinstance(row, dict) and row.get(
                    "proof_level") in (
                    "handed_off", "received", "acked") \
                    and row.get("dedupe_key"):
                keys.append(row["dedupe_key"])
        for key in keys:
            if isinstance(key, str) and (
                    key not in delivered
                    or (issued is not None and (
                        delivered[key] is None
                        or issued > delivered[key]))):
                delivered[key] = issued
    return delivered, previous_hash, None


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
        audit_watch_result: Any, authorize: Any,
        channels: Any, targets: Any, quiet_events: Any,
        deliver_events: Any, max_attempts: Any,
        retry_base_s: Any, delivery_attempt: Any,
        delivery_cooldown_s: Any, prior_delivery: Any,
        sender: Callable | None, clock: Callable | None,
        now: float, delivery_receipt: Any = "") -> dict[str, Any]:
    # Verify-only (GET pure-read): a supplied delivery
    # receipt is hash-recomputed and shape-checked; no
    # sender is consulted and nothing is encoded or sent.
    if delivery_receipt not in (None, "") and \
            audit_watch_result in (None, ""):
        secret = _secret_shaped(delivery_receipt,
                                "delivery_receipt")
        if secret:
            return _bad(
                "secret-shaped payload refused named at "
                f"{secret}; verify refuses to echo a "
                "credential (nothing verified or sent)")
        obj, parse_error = _parse_audit_input(
            "delivery_receipt", delivery_receipt)
        if parse_error:
            return parse_error
        receipt_obj = obj.get("receipt") if isinstance(
            obj, dict) and isinstance(
            obj.get("receipt"), dict) else obj
        if not isinstance(receipt_obj, dict) or not \
                receipt_obj.get("receipt_hash"):
            return _bad(
                "delivery_receipt carries no receipt_hash "
                "(verify refused named)")
        if receipt_obj.get("kind") not in (
                None, _AWDAWDAWDAWD_DELIVERY_KIND):
            return _bad(
                "delivery_receipt kind must be "
                + _AWDAWDAWDAWD_DELIVERY_KIND
                + " (a receipt from another seam does not "
                "verify here; refused named)")
        expected = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt_obj.get("audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash"),
            "event_names": receipt_obj.get("event_names"),
            "channel_receipt_hashes":
                receipt_obj.get("channel_receipt_hashes"),
            "suppressed_event_names":
                receipt_obj.get("suppressed_event_names"),
            "authorized": receipt_obj.get("authorized")})
        verified = expected == receipt_obj["receipt_hash"]
        return {
            "ok": True,
            "action": "transit_reroute_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery",
            "verification": {
                "delivery_receipt_hash_verified": verified,
                "verify_pure_read_named": True,
                "sender_called_named": False,
                "supplied_receipt_hash":
                    receipt_obj.get("receipt_hash")},
            "delivery_state": receipt_obj.get(
                "delivery_state"),
            "sender_not_injected_named": True,
            "rung_down_named": bool(
                receipt_obj.get("rung_down_named")),
            "below_threshold_movement_named":
                receipt_obj.get(
                    "below_threshold_movement_named"),
            "external_send_claimed": False,
            "live_delivery_claimed": False,
            "ack_means_fixed_named": False,
            "provenance": _awdawdawdawd_delivery_prov(
                "verify-only hash recomputation over a "
                "caller-owned delivery receipt; GET "
                "pure-read, no sender, no external send")}
    # Strict authorization, exactly as the watch delivery
    # seam: only boolean True authorizes a handoff.
    if not isinstance(authorize, bool):
        return _bad(
            "authorize must be a strict boolean "
            f"(true/false); got {authorize!r} (refused "
            "named, nothing encoded or sent)")
    receipt, events, error = \
        _parse_awdawdawdawd_delivery_input(
            audit_watch_result)
    if error:
        return error
    channel_list = _parse_delivery_channels(channels)
    if isinstance(channel_list, dict):
        return channel_list
    target_map = _parse_delivery_targets(
        targets, channel_list)
    if isinstance(target_map, dict) and target_map.get(
            "ok") is False:
        return target_map
    attempts_cap = _int("max_attempts", max_attempts, 1,
                        MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempts_cap, dict):
        return attempts_cap
    base_s = _int("retry_base_s", retry_base_s, 1,
                  MAX_DELIVERY_RETRY_BASE_S)
    if isinstance(base_s, dict):
        return base_s
    attempt = _int("delivery_attempt", delivery_attempt,
                   1, MAX_DELIVERY_ATTEMPTS)
    if isinstance(attempt, dict):
        return attempt
    if attempt > attempts_cap:
        return _bad(
            f"delivery_attempt {attempt} exceeds "
            f"max_attempts {attempts_cap} (refused "
            "named; the retry budget is not silently "
            "extended)")
    cooldown_s = _int(
        "delivery_cooldown_s", delivery_cooldown_s, 0,
        MAX_AWDAWDAWDAWD_DELIVERY_COOLDOWN_S)
    if isinstance(cooldown_s, dict):
        return cooldown_s
    quiet = _parse_csv_list("quiet_events", quiet_events,
                            40)
    if isinstance(quiet, dict):
        return quiet
    quiet = [name.lower() for name in quiet]
    bad_quiet = [name for name in quiet
                 if name not in AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_quiet:
        return _bad(
            f"unknown quiet_events {bad_quiet}; "
            "vocabulary: " + ",".join(AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS))
    selected = _parse_csv_list(
        "deliver_events", deliver_events, 40)
    if isinstance(selected, dict):
        return selected
    selected = [name.lower() for name in selected]
    bad_selected = [name for name in selected
                    if name not in AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS]
    if bad_selected:
        return _bad(
            f"unknown deliver_events {bad_selected}; "
            "vocabulary: " + ",".join(AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS))
    # The shared default quiet set is no_change; for the
    # audit watch a baseline is also not an alert, so the
    # default expands to baseline+no_change, named --
    # unless the caller explicitly selected baseline in
    # deliver_events, which is an explicit override.
    default_quiet_expanded = (
        quiet == ["no_change"]
        and "baseline" not in selected)
    if default_quiet_expanded:
        quiet = ["baseline", "no_change"]
    delivered_keys, previous_delivery_hash, error = \
        _parse_prior_awdawdawdawd_delivery(prior_delivery)
    if error:
        return error
    # Secret-shaped refusal before any encoding is handed
    # anywhere; the refusal names the path, never value.
    for label, payload in (
            ("audit_watch_result", receipt),
            ("audit_watch_events", events),
            ("delivery_targets", target_map)):
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; credentials belong to the "
                "injected sender, never to the "
                "audit-watch payload, targets, or "
                "rendered text (nothing encoded or sent)")
    clock_now = now
    if clock is not None:
        if not callable(clock):
            return _bad("clock must be a callable "
                        "returning epoch seconds")
        try:
            clock_now = float(clock())
        except Exception as exc:
            return _bad(
                "injected clock failed named: "
                f"{type(exc).__name__}")
        if not math.isfinite(clock_now):
            return _bad("injected clock must return "
                        "finite epoch seconds")
    if sender is not None and not callable(sender):
        return _bad("sender must be a callable seam or "
                    "None")
    sender_kind = None
    fixture_sender = False
    if sender is not None:
        sender_kind = str(getattr(
            sender, "sender_kind",
            "injected_sender_unlabelled"))[:80]
        if _secret_shaped(sender_kind, "sender_kind"):
            sender_kind = "injected_sender_redacted_named"
        fixture_sender = "fixture" in sender_kind.lower()
    event_names = [event["event"] for event in events]
    deliverable = [event for event in events
                   if event["event"] not in quiet
                   and (not selected
                        or event["event"] in selected)]
    deliverable_names = [event["event"]
                         for event in deliverable]
    suppressed_names = [name for name in event_names
                        if name not in deliverable_names]
    fixture_as_live = "fixture_as_live" in event_names
    rows: list[dict[str, Any]] = []
    for channel in channel_list:
        target = target_map[channel]
        target_hash = _canonical_hash(
            {"channel": channel, "target": target})
        dedupe_key = _canonical_hash({
            "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                receipt["receipt_hash"],
            "event_names": deliverable_names,
            "channel": channel,
            "target_hash": target_hash})
        row: dict[str, Any] = {
            "channel": channel,
            "target_masked": _mask_delivery_target(
                channel, target),
            "target_hash": target_hash,
            "dedupe_key": dedupe_key,
            "attempt": attempt,
            "proof_level": "encoded",
            "proof_rank": 0,
            "sender_status_named": None,
            "retry_plan": None,
            "dead_letter_named": False,
            "fixture_sender_named": fixture_sender,
            "provenance": _awdawdawdawd_delivery_prov(
                "encoded locally; handoff only via the "
                "injected sender seam under strict "
                "authorization")}
        prior_issued = delivered_keys.get(dedupe_key)
        already = dedupe_key in delivered_keys
        redelivery = bool(
            already and cooldown_s > 0
            and prior_issued is not None
            and clock_now - prior_issued >= cooldown_s)
        if not deliverable:
            row["status"] = "suppressed_quiet_named"
            row["suppressed_event_names"] = \
                suppressed_names
            row["payload"] = None
            row["payload_hash"] = None
        elif already and not redelivery and \
                cooldown_s > 0 and prior_issued is not None:
            row["status"] = "cooldown_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_s_named"] = cooldown_s
            row["prior_issued_at_epoch_named"] = \
                prior_issued
            row["retry_after_epoch"] = \
                prior_issued + cooldown_s
            row["prior_issued_in_future_named"] = \
                prior_issued > clock_now
        elif already and not redelivery:
            row["status"] = "duplicate_suppressed_named"
            row["payload"] = None
            row["payload_hash"] = None
            row["cooldown_disabled_named"] = \
                cooldown_s == 0
            row["prior_issued_at_epoch_named"] = \
                prior_issued
        else:
            if redelivery:
                row["redelivery_after_cooldown_named"] = \
                    True
                row["cooldown_s_named"] = cooldown_s
                row["prior_issued_at_epoch_named"] = \
                    prior_issued
            payload = _render_awdawdawdawd_delivery(
                channel, receipt, deliverable, dedupe_key)
            found = _secret_shaped(payload,
                                   "rendered_payload")
            if found:
                return _bad(
                    "secret-shaped rendered payload "
                    f"refused named at {found} (nothing "
                    "sent)")
            row["payload"] = payload
            row["payload_chars"] = len(payload)
            row["payload_hash"] = _canonical_hash(payload)
            cap = _DELIVERY_PAYLOAD_CAPS[channel]
            if len(payload) > cap:
                row["status"] = "payload_too_large_named"
                row["payload_cap_chars"] = cap
                row["dead_letter_named"] = True
                row["dead_letter_reason_named"] = \
                    "payload_too_large_named"
            elif not authorize:
                row["status"] = \
                    "encoded_not_authorized_named"
            elif sender is None:
                row["status"] = \
                    "encoded_no_sender_injected_named"
            else:
                envelope = {
                    "channel": channel, "target": target,
                    "payload": payload,
                    "dedupe_key": dedupe_key,
                    "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                        receipt["receipt_hash"],
                    "event_names": deliverable_names,
                    "attempt": attempt,
                    "max_attempts": attempts_cap}
                try:
                    answer = sender(envelope)
                except Exception as exc:
                    answer = {
                        "status": "nack",
                        "error":
                            "sender_exception_named: "
                            f"{type(exc).__name__}",
                        "retryable": True}
                if not isinstance(answer, dict) or str(
                        answer.get("status") or ""
                        ).lower() not in (
                        set(_DELIVERY_SENDER_STATUSES)
                        | {"nack", "rejected", "failed"}):
                    answer = {
                        "status": "nack",
                        "error":
                            "invalid_sender_response_named",
                        "retryable": False}
                sender_status = str(
                    answer["status"]).lower()
                row["sender_status_named"] = sender_status
                if answer.get("provider_id") is not None:
                    provider_id = str(
                        answer["provider_id"])[:120]
                    row["provider_id_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            provider_id, "provider_id")
                        else provider_id)
                if sender_status in \
                        _DELIVERY_SENDER_STATUSES:
                    proof = _DELIVERY_SENDER_STATUSES[
                        sender_status]
                    row["proof_level"] = proof
                    row["proof_rank"] = \
                        DELIVERY_PROOF_LEVELS.index(proof)
                    row["status"] = \
                        f"handed_to_sender_{proof}"
                else:
                    row["status"] = "sender_nack_named"
                    sender_error = str(
                        answer.get("error")
                        or "nack without error named"
                        )[:200]
                    row["sender_error_named"] = (
                        "redacted_secret_shaped_named"
                        if _secret_shaped(
                            sender_error, "sender_error")
                        else sender_error)
                    retryable = answer.get(
                        "retryable") is True
                    if retryable and \
                            attempt < attempts_cap:
                        delay = min(
                            base_s * (2 ** (attempt - 1)),
                            MAX_DELIVERY_RETRY_DELAY_S)
                        row["retry_plan"] = {
                            "next_attempt": attempt + 1,
                            "max_attempts": attempts_cap,
                            "delay_s": delay,
                            "not_before_epoch":
                                clock_now + delay,
                            "clock_source_named":
                                "injected_clock" if clock
                                else "now_parameter",
                            "scheduler_claimed": False,
                            "note": "bounded retry plan "
                                    "only; no scheduler "
                                    "runs it and no "
                                    "sleep happens here "
                                    "— the caller "
                                    "re-invokes at/after "
                                    "not_before_epoch"}
                    elif retryable:
                        row["retries_exhausted_named"] = \
                            True
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "retries_exhausted_named"
                    else:
                        row["retryable_named"] = False
                        row["dead_letter_named"] = True
                        row["dead_letter_reason_named"] = \
                            "non_retryable_nack_named"
        row["channel_receipt_hash"] = _canonical_hash({
            "previous_delivery_hash":
                previous_delivery_hash,
            "dedupe_key": dedupe_key,
            "channel": channel,
            "target_hash": target_hash,
            "payload_hash": row.get("payload_hash"),
            "proof_level": row["proof_level"],
            "status": row["status"],
            "attempt": attempt})
        rows.append(row)
    handed = [row for row in rows
              if row["proof_rank"] >= 1]
    not_handed = [row for row in rows
                  if row["proof_rank"] < 1]
    dead = [row for row in rows if row["dead_letter_named"]]
    suppressed_rows = [row for row in rows if row[
        "status"] in ("suppressed_quiet_named",
                      "duplicate_suppressed_named",
                      "cooldown_suppressed_named")]
    if not deliverable:
        delivery_state = "suppressed_quiet_named"
    elif handed and not_handed:
        delivery_state = "partial_delivery_named"
    elif handed:
        delivery_state = "handed_to_sender_seam_named"
    elif dead and len(dead) == len(rows):
        delivery_state = "dead_letter_named"
    elif suppressed_rows and len(suppressed_rows) == \
            len(rows):
        delivery_state = (
            "cooldown_suppressed_named" if any(
                row["status"]
                == "cooldown_suppressed_named"
                for row in rows)
            else "duplicate_suppressed_named")
    elif not authorize:
        delivery_state = "encoded_not_authorized_named"
    elif sender is None:
        delivery_state = \
            "encoded_no_sender_injected_named"
    else:
        delivery_state = "no_handoff_named"
    delivery_receipt = {
        "receipt_version": 1,
        "kind": _AWDAWDAWDAWD_DELIVERY_KIND,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes": [
            row["channel_receipt_hash"] for row in rows],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize,
        "previous_delivery_hash":
            previous_delivery_hash,
        "delivered_dedupe_keys": sorted(
            row["dedupe_key"] for row in handed),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "delivery_state": delivery_state,
        "cooldown_s": cooldown_s,
        "issued_at_epoch": clock_now,
        "delivery_state_owner": "caller",
        "persistence_claimed": False,
        "scheduler_claimed": False,
        "rung_down_named": bool(
            "rung_down" in event_names
            or (receipt.get("snapshot") or {}).get(
                "rung_down_named")),
        "below_threshold_movement_named": {
            field: (receipt.get("below_threshold")
                    or {}).get(field)
            for field in (
                "verdict_transition_named",
                "chain_head_changed_named",
                "receipt_count_delta_named")},
        "external_delivery_claimed": False}
    delivery_receipt["receipt_hash"] = _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": deliverable_names,
        "channel_receipt_hashes":
            delivery_receipt["channel_receipt_hashes"],
        "suppressed_event_names": suppressed_names,
        "authorized": authorize})
    return {
        "ok": True,
        "action":
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery",
        "delivery_state": delivery_state,
        "partial_delivery_named": bool(
            handed and not_handed and deliverable),
        "dead_letter_named": bool(dead),
        "dead_letter_channel_names": [
            row["channel"] for row in dead],
        "authorized": authorize,
        "sender_injected_named": sender is not None,
        "sender_not_injected_named": sender is None,
        "rung_down_named":
            delivery_receipt["rung_down_named"],
        "below_threshold_movement_named":
            delivery_receipt[
                "below_threshold_movement_named"],
        "sender_kind_named": sender_kind,
        "fixture_sender_labelled_named":
            fixture_sender,
        "fixture_never_live_named": bool(
            fixture_sender or fixture_as_live),
        "fixture_as_live_named": fixture_as_live,
        "ack_means_fixed_named": False,
        "built_in_sender_named": False,
        "encode_only_without_injected_sender_named":
            sender is None,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "proof_levels": list(DELIVERY_PROOF_LEVELS),
        "proof_note": (
            "encoded != handed_off != received != "
            "acked; a level is claimed only from the "
            "injected sender's own answer, and even "
            "acked is the sender's report, not this "
            "organ observing the far side; a fixture "
            "sender's ack is labelled fixture and is "
            "never live delivery"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt["receipt_hash"],
        "event_names": event_names,
        "deliverable_event_names": deliverable_names,
        "suppressed_event_names": suppressed_names,
        "suppression_receipted_named": bool(
            suppressed_names),
        "quiet_events_named": quiet,
        "default_quiet_expanded_named":
            default_quiet_expanded,
        "cooldown_s_named": cooldown_s,
        "cooldown_disabled_named": cooldown_s == 0,
        "channels": rows,
        "receipt": delivery_receipt,
        "coverage_note": (
            "delivery seam only: this organ renders "
            "and hash-binds PR #287 audit-watch events and "
            "hands envelopes to a caller-injected "
            "sender under strict boolean "
            "authorization; it contains no telegram/"
            "whatsapp/http/file sender (the HTTP "
            "endpoint injects none, so endpoint proof "
            "is encode-only named, delivery is "
            "POST-only and verify is GET pure-read), runs no scheduler, persists no "
            "dedupe/cooldown/chain state (the caller "
            "passes prior_delivery back), and claims "
            "no external or live delivery"),
        "provenance": _awdawdawdawd_delivery_prov(
            "hash-verified PR #287 audit-watch receipt encoded "
            "per allowlisted channel; handoff via "
            "injected sender seam only")}


# --- Transit PR #303 audit-watch delivery audit (read-only) --
# Read-only audit over caller-owned PR #303 audit-watch
# delivery results/receipts (the PR #303 seam, stacked on
# PR #287): delivery, channel, and dedupe hash
# recomputation exactly as that seam issued them,
# ack/nack/partial/retry/dead-letter completeness,
# dedupe/cooldown violations, sender-not-injected/
# rung-down/below-threshold-movement naming audited,
# fixture-as-live and ack-as-fixed critical, secret-echo
# refusal, closed finding vocabulary, hash receipt +
# verify, escaped digest. No sender is called, no socket
# opened, nothing persisted: MEM_READ, and the HTTP
# endpoint shape is a pure read (GET). Even a clean
# verdict proves only internal consistency of caller-
# owned receipts under unkeyed sha256 -- not authenticity,
# not far-side receipt, and never that the underlying
# audit findings are fixed; ack is never fixed and a
# fixture is never live.
AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS = (
    "receipt_entry_not_object",
    "delivery_receipt_hash_missing",
    "delivery_receipt_hash_mismatch",
    "receipt_kind_mismatch",
    "receipt_version_unsupported",
    "duplicate_receipt_hash",
    "chain_link_mismatch",
    "chain_head_unanchored",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_hash_missing",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "event_names_outside_vocab",
    "event_names_mismatch",
    "suppressed_overlap_deliverable",
    "suppressed_not_receipted",
    "authorized_not_bool",
    "handoff_without_authorization",
    "delivered_dedupe_keys_mismatch",
    "delivery_state_mismatch",
    "partial_flag_mismatch",
    "channel_rows_absent_named",
    "channel_receipt_count_mismatch",
    "channel_receipt_hashes_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_outside_allowlist",
    "duplicate_channel_row",
    "proof_level_outside_vocab",
    "proof_rank_mismatch",
    "status_proof_mismatch",
    "sender_status_proof_mismatch",
    "ack_without_sender_status",
    "sender_kind_missing_on_handoff",
    "built_in_sender_claimed",
    "nack_without_error_named",
    "retry_disposition_missing",
    "retry_plan_invalid",
    "retry_not_before_mismatch",
    "retry_attempt_exceeds_max",
    "attempt_outside_bounds",
    "attempt_mismatch_within_receipt",
    "retries_exhausted_with_retry_plan",
    "dead_letter_named_unresolved",
    "dead_letter_flag_mismatch",
    "retry_overdue_unattempted",
    "attempt_replay",
    "attempt_sequence_gap",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "duplicate_suppressed_without_prior",
    "cooldown_row_mismatch",
    "redelivery_not_justified",
    "dedupe_key_mismatch",
    "target_hash_missing",
    "raw_target_present",
    "payload_on_suppressed_row",
    "payload_hash_mismatch",
    "payload_chars_mismatch",
    "payload_over_cap",
    "cooldown_violation",
    "issued_at_missing",
    "issued_at_regression",
    "issued_at_in_future",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_labelling_mismatch",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
    "below_threshold_movement_missing",
    "rung_down_flag_mismatch",
    "sender_not_injected_flag_mismatch",
)
_AWDAWDAWDAWD_AUDIT_CRITICAL = frozenset({
    "delivery_receipt_hash_mismatch",
    "channel_receipt_hash_mismatch",
    "channel_receipt_hashes_mismatch",
    "chain_link_mismatch",
    "prior_receipt_hash_mismatch",
    "prior_receipt_kind_mismatch",
    "audit_watch_receipt_mismatch",
    "audit_watch_receipt_hash_mismatch",
    "handoff_without_authorization",
    "duplicate_handoff_dedupe_key",
    "dedupe_violation_prior_delivery",
    "dedupe_key_mismatch",
    "raw_target_present",
    "built_in_sender_claimed",
    "external_claim_flag_true",
    "fixture_sender_claimed_live",
    "fixture_as_live_not_named",
    "ack_claimed_fixed",
    "audit_receipt_hash_mismatch",
    "audit_receipt_binding_mismatch",
})
_AWDAWDAWDAWD_AUDIT_INFO = frozenset({
    "chain_head_unanchored",
    "channel_rows_absent_named",
})
_AWDAWDAWDAWD_AUDIT_ENCODED_STATUSES = frozenset({
    "suppressed_quiet_named", "duplicate_suppressed_named",
    "cooldown_suppressed_named", "payload_too_large_named",
    "encoded_not_authorized_named",
    "encoded_no_sender_injected_named",
    "sender_nack_named"})


def _awdawdawdawd_audit_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_delivery_"
                      "audit",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit"],
            "note": note}


def _awdawdawdawd_delivery_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash"),
        "event_names": receipt.get("event_names"),
        "channel_receipt_hashes":
            receipt.get("channel_receipt_hashes"),
        "suppressed_event_names":
            receipt.get("suppressed_event_names"),
        "authorized": receipt.get("authorized")})


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
        delivery_receipts: Any, prior_delivery: Any,
        audit_watch_result: Any, delivery_audit_receipt: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        now: float) -> dict[str, Any]:
    cooldown = _int("audit_cooldown_s", audit_cooldown_s, 0,
                    MAX_AUDIT_COOLDOWN_S)
    if isinstance(cooldown, dict):
        return cooldown
    if audit_as_of_epoch in (None, ""):
        as_of = float(now)
    else:
        parsed_as_of = _num("audit_as_of_epoch",
                            audit_as_of_epoch, 0, 4_102_444_800)
        if isinstance(parsed_as_of, dict):
            return parsed_as_of
        as_of = parsed_as_of
    receipts_obj, error = _parse_audit_input(
        "delivery_receipts", delivery_receipts)
    if error:
        return error
    prior_obj, error = _parse_audit_input(
        "prior_delivery", prior_delivery)
    if error:
        return error
    watch_obj, error = _parse_audit_input(
        "audit_watch_result", audit_watch_result)
    if error:
        return error
    audit_receipt_obj, error = _parse_audit_input(
        "delivery_audit_receipt", delivery_audit_receipt)
    if error:
        return error
    if receipts_obj is None and audit_receipt_obj is None:
        return _bad(
            "delivery_receipts is required: PR #303 "
            "audit-watch delivery result(s)/"
            "receipt(s) to audit (or a "
            "delivery_audit_receipt to verify)")
    # Secret echo refusal before any finding: paths only,
    # never values, in findings, digest, or receipt.
    for label, payload in (
            ("delivery_receipts", receipts_obj),
            ("prior_delivery", prior_obj),
            ("audit_watch_result", watch_obj),
            ("delivery_audit_receipt", audit_receipt_obj)):
        if payload is None:
            continue
        found = _secret_shaped(payload, label)
        if found:
            return _bad(
                "secret-shaped payload refused named at "
                f"{found}; an audit never echoes a "
                "credential into a finding, digest, or "
                "receipt (nothing audited)")
    items: list = []
    if receipts_obj is not None:
        items = receipts_obj if isinstance(
            receipts_obj, list) else [receipts_obj]
        if not 1 <= len(items) <= MAX_AUDIT_RECEIPTS:
            return _bad(
                "delivery_receipts must carry 1.."
                f"{MAX_AUDIT_RECEIPTS} receipts "
                "(refused, not truncated)")
    findings: list[dict[str, Any]] = []

    def flag(code: str, receipt_index: Any = None,
             channel: Any = None, detail: str = "") -> None:
        assert code in AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS, code
        severity = ("critical"
                    if code in _AWDAWDAWDAWD_AUDIT_CRITICAL
                    else "info" if code in _AWDAWDAWDAWD_AUDIT_INFO
                    else "major")
        findings.append({
            "code": code, "severity": severity,
            "receipt_index": receipt_index,
            "channel": (_audit_escape(channel, 40)
                        if channel is not None else None),
            "detail_named": _audit_escape(detail)})

    # Optional audit-watch receipt cross-binding, lenient: a
    # tampered audit-watch receipt is a finding, not a
    # refusal, because naming the break is the audit's job.
    watch_hash = None
    if watch_obj is not None:
        watch_receipt = _audit_receipt_of(watch_obj)
        if not isinstance(watch_receipt, dict) or not \
                watch_receipt.get("receipt_hash"):
            flag("audit_watch_receipt_hash_missing",
                 detail="audit_watch_result carries no "
                        "receipt_hash")
        else:
            watch_hash = watch_receipt["receipt_hash"]
            expected_watch = _canonical_hash({
                "spec": watch_receipt.get("spec"),
                "previous_hash":
                    watch_receipt.get("previous_hash"),
                "snapshot": watch_receipt.get("snapshot"),
                "event_names":
                    watch_receipt.get("event_names")})
            if expected_watch != watch_hash:
                flag("audit_watch_receipt_hash_mismatch",
                     detail="audit-watch receipt does not "
                            "bind spec/previous/snapshot/"
                            "events")
    # Prior chain context for this seam only, lenient: its
    # delivered dedupe keys and head anchor the audited
    # chain; foreign-seam or tampered priors are flagged,
    # never trusted silently.
    prior_delivered: dict[str, Any] = {}
    prior_head = None
    if prior_obj is not None:
        prior_items = prior_obj if isinstance(
            prior_obj, list) else [prior_obj]
        if len(prior_items) > MAX_AUDIT_RECEIPTS:
            return _bad(
                "prior_delivery must carry at most "
                f"{MAX_AUDIT_RECEIPTS} receipts for audit")
        for prior_item in prior_items:
            prior_receipt = _audit_receipt_of(prior_item)
            if not isinstance(prior_receipt, dict) or not \
                    prior_receipt.get("receipt_hash"):
                flag("prior_receipt_hash_mismatch",
                     detail="prior entry carries no "
                            "receipt_hash")
                continue
            if prior_receipt.get("kind") not in (
                    None, _AWDAWDAWDAWD_DELIVERY_KIND):
                flag("prior_receipt_kind_mismatch",
                     detail="prior receipt is from another "
                            "seam and does not dedupe this one")
            if _awdawdawdawd_delivery_receipt_expected(prior_receipt) \
                    != prior_receipt["receipt_hash"]:
                flag("prior_receipt_hash_mismatch",
                     detail="prior PR #303 audit-watch delivery "
                            "receipt hash does not recompute")
            prior_head = prior_receipt["receipt_hash"]
            issued_prior = prior_receipt.get("issued_at_epoch")
            if isinstance(prior_item, dict):
                for row in prior_item.get("channels") or []:
                    if isinstance(row, dict) and row.get(
                            "proof_level") in (
                            "handed_off", "received",
                            "acked") and row.get("dedupe_key"):
                        prior_delivered[row["dedupe_key"]] = \
                            issued_prior
            for key in prior_receipt.get(
                    "delivered_dedupe_keys") or []:
                prior_delivered.setdefault(key, issued_prior)
    counts = {"receipts": len(items), "bare_receipts": 0,
              "channel_rows": 0, "acked": 0, "received": 0,
              "handed_off": 0, "encoded": 0, "nack": 0,
              "duplicate_suppressed": 0,
              "cooldown_suppressed": 0,
              "quiet_suppressed": 0, "partial_receipts": 0,
              "dead_letters": 0, "retry_pending": 0,
              "retry_overdue": 0, "fixture_receipts": 0,
              "below_threshold_movement_named": 0,
              "rung_down_named": 0,
              "sender_not_injected_named": 0}
    dead_letters: list[dict[str, Any]] = []
    retry_pending: list[dict[str, Any]] = []
    audited_hashes: list = []
    seen_receipt_hashes: set = set()
    handed_dedupe: dict[str, int] = {}
    attempts_by_dedupe: dict[str, list] = {}
    last_handoff_by_target: dict[tuple, float] = {}
    previous_hash = prior_head
    previous_issued: float | None = None
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            flag("receipt_entry_not_object", index,
                 detail="entry is not an object")
            audited_hashes.append(None)
            continue
        receipt = _audit_receipt_of(item)
        rows = item.get("channels")
        rows_present = isinstance(rows, list)
        if not rows_present:
            rows = []
            counts["bare_receipts"] += 1
            flag("channel_rows_absent_named", index,
                 detail="bare receipt: ack/nack/retry "
                        "completeness unverifiable named")
        receipt_hash = receipt.get("receipt_hash")
        audited_hashes.append(receipt_hash)
        if not receipt_hash:
            flag("delivery_receipt_hash_missing", index)
        else:
            if receipt_hash in seen_receipt_hashes:
                flag("duplicate_receipt_hash", index)
            seen_receipt_hashes.add(receipt_hash)
            if _awdawdawdawd_delivery_receipt_expected(receipt) \
                    != receipt_hash:
                flag("delivery_receipt_hash_mismatch", index,
                     detail="receipt hash does not "
                            "recompute from audit-watch hash, "
                            "events, channel hashes, "
                            "suppressed, authorized")
        if receipt.get("kind") not in (
                None, _AWDAWDAWDAWD_DELIVERY_KIND):
            flag("receipt_kind_mismatch", index,
                 detail=f"kind={receipt.get('kind')}")
        if receipt.get("receipt_version") not in (None, 1):
            flag("receipt_version_unsupported", index,
                 detail="receipt_version="
                        f"{receipt.get('receipt_version')}")
        link = receipt.get("previous_delivery_hash")
        if index == 0 and prior_head is None:
            if link is not None:
                flag("chain_head_unanchored", index,
                     detail="first previous_delivery_hash "
                            "has no prior_delivery anchor")
        elif link != previous_hash:
            flag("chain_link_mismatch", index,
                 detail="previous_delivery_hash does not "
                        "name the preceding receipt")
        previous_hash = receipt_hash
        issued = receipt.get("issued_at_epoch")
        issued_ok = isinstance(issued, (int, float)) \
            and not isinstance(issued, bool) \
            and math.isfinite(float(issued))
        if not issued_ok:
            flag("issued_at_missing", index)
            issued = None
        else:
            issued = float(issued)
            if previous_issued is not None \
                    and issued < previous_issued:
                flag("issued_at_regression", index)
            if issued > as_of + 300:
                flag("issued_at_in_future", index)
            previous_issued = issued
        authorized = receipt.get("authorized")
        if not isinstance(authorized, bool):
            flag("authorized_not_bool", index,
                 detail="authorized must be a strict bool")
        if not receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash"):
            flag("audit_watch_receipt_hash_missing", index)
        elif watch_hash is not None and receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash") != watch_hash:
            flag("audit_watch_receipt_mismatch", index,
                 detail="delivery binds a different "
                        "audit-watch receipt than supplied")
        event_names = receipt.get("event_names")
        if not isinstance(event_names, list) or any(
                name not in AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS
                for name in event_names or []):
            flag("event_names_outside_vocab", index)
            event_names = event_names if isinstance(
                event_names, list) else []
        suppressed = receipt.get("suppressed_event_names")
        suppressed = suppressed if isinstance(
            suppressed, list) else []
        if set(suppressed) & set(event_names):
            flag("suppressed_overlap_deliverable", index)
        if rows_present:
            if item.get("deliverable_event_names") \
                    is not None and item.get(
                        "deliverable_event_names") \
                    != event_names:
                flag("event_names_mismatch", index)
            if item.get("suppressed_event_names") \
                    is not None and item.get(
                        "suppressed_event_names") \
                    != suppressed:
                flag("suppressed_not_receipted", index)
            channel_hashes = receipt.get(
                "channel_receipt_hashes")
            if not isinstance(channel_hashes, list) \
                    or len(channel_hashes) != len(rows):
                flag("channel_receipt_count_mismatch", index)
            elif channel_hashes != [
                    row.get("channel_receipt_hash")
                    if isinstance(row, dict) else None
                    for row in rows]:
                flag("channel_receipt_hashes_mismatch",
                     index)
        # Claim and fixture labelling: this organ never
        # claims external or live delivery, a scheduler,
        # persistence, or a built-in sender; a fixture
        # sender behind such a claim is fixture-as-live.
        claim_true = [name for name in _AUDIT_CLAIM_FLAGS
                      if item.get(name) is True
                      or receipt.get(name) is True]
        sender_kind = str(item.get("sender_kind_named")
                          or "")
        fixture_sender = "fixture" in sender_kind.lower() \
            or item.get("fixture_sender_labelled_named") \
            is True
        if fixture_sender:
            counts["fixture_receipts"] += 1
            if item.get("fixture_sender_labelled_named") \
                    is not True or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_labelling_mismatch", index,
                     detail="fixture sender not labelled "
                            "fixture/never-live")
        if claim_true:
            flag("external_claim_flag_true", index,
                 detail="claimed: " + ",".join(claim_true))
            if fixture_sender:
                flag("fixture_sender_claimed_live", index,
                     detail="fixture sender behind a live/"
                            "external claim; fixture is "
                            "never live")
        if item.get("built_in_sender_named") is True:
            flag("built_in_sender_claimed", index,
                 detail="seam has no built-in sender")
        if rows_present and item.get(
                "ack_means_fixed_named") is not False:
            flag("ack_claimed_fixed", index,
                 detail="ack_means_fixed_named is not "
                        "false; an ack never means the "
                        "underlying findings are fixed")
        # PR #303 naming audited: below-threshold movement
        # carried by name, rung-down flag consistent with
        # the delivered events, sender-not-injected flag
        # the exact negation of sender-injected. A receipt
        # that drops or contradicts the naming is flagged,
        # never silently cleaned up.
        movement = receipt.get(
            "below_threshold_movement_named")
        if isinstance(movement, dict) and all(
                field in movement for field in (
                    "verdict_transition_named",
                    "chain_head_changed_named",
                    "receipt_count_delta_named")):
            counts["below_threshold_movement_named"] += 1
        else:
            flag("below_threshold_movement_missing", index,
                 detail="receipt drops PR #287 "
                        "below-threshold movement naming")
        if receipt.get("rung_down_named") is True:
            counts["rung_down_named"] += 1
        if not isinstance(
                receipt.get("rung_down_named"), bool) or (
                "rung_down" in event_names
                and receipt.get("rung_down_named")
                is not True):
            flag("rung_down_flag_mismatch", index,
                 detail="rung_down_named is not a strict "
                        "bool consistent with event_names")
        if rows_present:
            if item.get("sender_not_injected_named") is True:
                counts["sender_not_injected_named"] += 1
            if item.get("sender_not_injected_named") \
                    is not (item.get(
                        "sender_injected_named") is not True):
                flag("sender_not_injected_flag_mismatch",
                     index,
                     detail="sender_not_injected_named is "
                            "not the exact negation of "
                            "sender_injected_named")
        if "fixture_as_live" in event_names and rows_present:
            if item.get("fixture_as_live_named") is not True \
                    or item.get(
                        "fixture_never_live_named") is not True:
                flag("fixture_as_live_not_named", index,
                     detail="fixture_as_live event delivered "
                            "without never-live naming")
        handed_rows = []
        attempts_seen: set = set()
        seen_channels: set = set()
        dead_channels: list = []
        for row in rows:
            if not isinstance(row, dict):
                flag("receipt_entry_not_object", index,
                     detail="channel row is not an object")
                continue
            counts["channel_rows"] += 1
            channel = row.get("channel")
            if channel not in DELIVERY_CHANNELS:
                flag("channel_outside_allowlist", index,
                     channel)
            if channel in seen_channels:
                flag("duplicate_channel_row", index, channel)
            seen_channels.add(channel)
            proof = row.get("proof_level")
            if proof not in DELIVERY_PROOF_LEVELS:
                flag("proof_level_outside_vocab", index,
                     channel, f"proof_level={proof}")
                proof_rank = -1
            else:
                proof_rank = DELIVERY_PROOF_LEVELS.index(
                    proof)
                counts[proof] += 1
                if row.get("proof_rank") != proof_rank:
                    flag("proof_rank_mismatch", index,
                         channel)
            status = row.get("status")
            sender_status = row.get("sender_status_named")
            if isinstance(status, str) and status.startswith(
                    "handed_to_sender_"):
                if status != f"handed_to_sender_{proof}":
                    flag("status_proof_mismatch", index,
                         channel)
            elif status in _AWDAWDAWDAWD_AUDIT_ENCODED_STATUSES:
                if proof != "encoded":
                    flag("status_proof_mismatch", index,
                         channel)
            if sender_status is not None:
                lowered = str(sender_status).lower()
                if lowered in _DELIVERY_SENDER_STATUSES:
                    if _DELIVERY_SENDER_STATUSES[lowered] \
                            != proof:
                        flag("sender_status_proof_mismatch",
                             index, channel)
                elif lowered in _AUDIT_NACK_STATUSES:
                    if proof != "encoded":
                        flag("sender_status_proof_mismatch",
                             index, channel)
                else:
                    flag("sender_status_proof_mismatch",
                         index, channel,
                         "sender status outside vocabulary")
            if proof_rank >= 1:
                handed_rows.append(row)
                if authorized is not True:
                    flag("handoff_without_authorization",
                         index, channel)
                if sender_status is None:
                    flag("ack_without_sender_status", index,
                         channel)
                if item.get("sender_injected_named") \
                        is not True or not sender_kind:
                    flag("sender_kind_missing_on_handoff",
                         index, channel)
            attempt = row.get("attempt")
            if not isinstance(attempt, int) \
                    or isinstance(attempt, bool) \
                    or not 1 <= attempt <= \
                    MAX_DELIVERY_ATTEMPTS:
                flag("attempt_outside_bounds", index, channel)
                attempt = None
            else:
                attempts_seen.add(attempt)
            if "target" in row:
                flag("raw_target_present", index, channel,
                     detail="rows carry masked target + "
                            "hash only")
            if not row.get("target_hash"):
                flag("target_hash_missing", index, channel)
            dedupe_key = row.get("dedupe_key")
            if dedupe_key and row.get("target_hash") \
                    and channel in DELIVERY_CHANNELS:
                expected_dedupe = _canonical_hash({
                    "audit_watch_delivery_audit_watch_delivery_"
                    "audit_watch_delivery_audit_watch_"
                    "delivery_audit_watch_receipt_hash": receipt.get(
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "receipt_hash"),
                    "event_names": event_names,
                    "channel": channel,
                    "target_hash": row["target_hash"]})
                if expected_dedupe != dedupe_key:
                    flag("dedupe_key_mismatch", index,
                         channel)
            payload = row.get("payload")
            if status in ("duplicate_suppressed_named",
                          "suppressed_quiet_named",
                          "cooldown_suppressed_named"):
                counts[{"duplicate_suppressed_named":
                        "duplicate_suppressed",
                        "cooldown_suppressed_named":
                        "cooldown_suppressed"}.get(
                            status, "quiet_suppressed")] += 1
                if payload is not None:
                    flag("payload_on_suppressed_row", index,
                         channel)
                if status in ("duplicate_suppressed_named",
                              "cooldown_suppressed_named") \
                        and dedupe_key not in prior_delivered \
                        and dedupe_key not in handed_dedupe:
                    flag("duplicate_suppressed_without_prior",
                         index, channel)
                if status == "cooldown_suppressed_named":
                    prior_issued = row.get(
                        "prior_issued_at_epoch_named")
                    cooldown_named = row.get("cooldown_s_named")
                    retry_after = row.get("retry_after_epoch")
                    if not isinstance(
                            prior_issued, (int, float)) \
                            or not isinstance(
                                cooldown_named, (int, float)) \
                            or not isinstance(
                                retry_after, (int, float)) \
                            or abs(retry_after - (
                                prior_issued
                                + cooldown_named)) > 1:
                        flag("cooldown_row_mismatch", index,
                             channel,
                             "retry_after != prior_issued "
                             "+ cooldown")
            if row.get("redelivery_after_cooldown_named") \
                    is True:
                prior_issued = row.get(
                    "prior_issued_at_epoch_named")
                cooldown_named = row.get("cooldown_s_named")
                if dedupe_key not in prior_delivered \
                        or not isinstance(
                            prior_issued, (int, float)) \
                        or not isinstance(
                            cooldown_named, (int, float)) \
                        or issued is None \
                        or issued - prior_issued \
                        < cooldown_named:
                    flag("redelivery_not_justified", index,
                         channel)
            if payload is not None:
                if row.get("payload_hash") != \
                        _canonical_hash(payload):
                    flag("payload_hash_mismatch", index,
                         channel)
                if row.get("payload_chars") is not None \
                        and row["payload_chars"] != \
                        len(str(payload)):
                    flag("payload_chars_mismatch", index,
                         channel)
                cap = _DELIVERY_PAYLOAD_CAPS.get(channel)
                if cap and len(str(payload)) > cap \
                        and status != \
                        "payload_too_large_named":
                    flag("payload_over_cap", index, channel)
            if row.get("channel_receipt_hash"):
                expected_channel = _canonical_hash({
                    "previous_delivery_hash": link,
                    "dedupe_key": dedupe_key,
                    "channel": channel,
                    "target_hash": row.get("target_hash"),
                    "payload_hash": row.get("payload_hash"),
                    "proof_level": proof,
                    "status": status,
                    "attempt": attempt})
                if expected_channel != row[
                        "channel_receipt_hash"]:
                    flag("channel_receipt_hash_mismatch",
                         index, channel)
            # Nack / retry / dead-letter completeness.
            row_dead = row.get("dead_letter_named") is True
            if status == "payload_too_large_named" \
                    and not row_dead:
                flag("dead_letter_flag_mismatch", index,
                     channel,
                     "over-cap payload not dead-lettered")
            if row_dead:
                dead_channels.append(channel)
                counts["dead_letters"] += 1
                dead_letters.append({
                    "receipt_index": index,
                    "channel": _audit_escape(channel, 40),
                    "dedupe_key": dedupe_key,
                    "attempt": attempt,
                    "reason_named": _audit_escape(
                        row.get("dead_letter_reason_named")
                        or "dead_letter_named"),
                    "disposition_named":
                        "dead_letter_unresolved_"
                        "operator_action_required"})
                flag("dead_letter_named_unresolved",
                     index, channel)
            if status == "sender_nack_named":
                counts["nack"] += 1
                if not row.get("sender_error_named"):
                    flag("nack_without_error_named", index,
                         channel)
                plan = row.get("retry_plan")
                exhausted = row.get(
                    "retries_exhausted_named") is True
                if plan and exhausted:
                    flag("retries_exhausted_with_retry_plan",
                         index, channel)
                if not plan and not exhausted and row.get(
                        "retryable_named") is not False:
                    flag("retry_disposition_missing", index,
                         channel)
                if (exhausted or row.get(
                        "retryable_named") is False) \
                        and not row_dead:
                    flag("dead_letter_flag_mismatch", index,
                         channel,
                         "terminal nack not dead-lettered")
                if isinstance(plan, dict):
                    counts["retry_pending"] += 1
                    next_attempt = plan.get("next_attempt")
                    max_attempts = plan.get("max_attempts")
                    delay = plan.get("delay_s")
                    not_before = plan.get(
                        "not_before_epoch")
                    if attempt is not None and \
                            next_attempt != attempt + 1:
                        flag("retry_plan_invalid", index,
                             channel,
                             "next_attempt != attempt+1")
                    if not isinstance(delay, (int, float)) \
                            or isinstance(delay, bool) \
                            or not 1 <= delay <= \
                            MAX_DELIVERY_RETRY_DELAY_S:
                        flag("retry_plan_invalid", index,
                             channel, "delay_s outside "
                                      "1..86400")
                    if isinstance(max_attempts, int) \
                            and attempt is not None \
                            and attempt >= max_attempts:
                        flag("retry_attempt_exceeds_max",
                             index, channel)
                    if issued is not None and isinstance(
                            delay, (int, float)) \
                            and isinstance(not_before,
                                           (int, float)) \
                            and abs(not_before
                                    - (issued + delay)) > 1:
                        flag("retry_not_before_mismatch",
                             index, channel)
                    if plan.get("scheduler_claimed") is True:
                        flag("external_claim_flag_true",
                             index, channel,
                             "retry plan claims a "
                             "scheduler")
                    retry_pending.append({
                        "receipt_index": index,
                        "channel": _audit_escape(
                            channel, 40),
                        "dedupe_key": dedupe_key,
                        "next_attempt": next_attempt,
                        "not_before_epoch": not_before})
            if dedupe_key and attempt is not None and (
                    status == "sender_nack_named"
                    or (isinstance(status, str)
                        and status.startswith(
                            "handed_to_sender_"))):
                attempts_by_dedupe.setdefault(
                    dedupe_key, []).append(
                        (index, attempt, channel, status))
            if proof_rank >= 1 and dedupe_key:
                redelivery = row.get(
                    "redelivery_after_cooldown_named") is True
                if dedupe_key in prior_delivered \
                        and not redelivery:
                    flag("dedupe_violation_prior_delivery",
                         index, channel)
                if dedupe_key in handed_dedupe \
                        and not redelivery:
                    flag("duplicate_handoff_dedupe_key",
                         index, channel)
                handed_dedupe.setdefault(dedupe_key, index)
                if cooldown and issued is not None:
                    target_key = (channel,
                                  row.get("target_hash"))
                    last = last_handoff_by_target.get(
                        target_key)
                    if last is not None and \
                            0 <= issued - last < cooldown:
                        flag("cooldown_violation", index,
                             channel,
                             "handoff to same channel+"
                             "target inside cooldown")
                    if last is None or issued > last:
                        last_handoff_by_target[
                            target_key] = issued
        if len(attempts_seen) > 1:
            flag("attempt_mismatch_within_receipt", index)
        if rows_present:
            expected_delivered = sorted(
                row["dedupe_key"] for row in handed_rows
                if row.get("dedupe_key"))
            if sorted(receipt.get(
                    "delivered_dedupe_keys") or []) \
                    != expected_delivered:
                flag("delivered_dedupe_keys_mismatch", index)
            if sorted(receipt.get(
                    "dead_letter_channel_names") or []) \
                    != sorted(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="receipt dead-letter channels "
                            "do not match rows")
            if item.get("dead_letter_named") is not None \
                    and bool(item.get("dead_letter_named")) \
                    != bool(dead_channels):
                flag("dead_letter_flag_mismatch", index,
                     detail="result dead-letter flag does "
                            "not match rows")
            not_handed = [row for row in rows
                          if isinstance(row, dict)
                          and row.get("proof_level")
                          == "encoded"]
            partial = bool(handed_rows and not_handed
                           and event_names)
            if partial:
                counts["partial_receipts"] += 1
            if item.get("partial_delivery_named") \
                    is not None and bool(item.get(
                        "partial_delivery_named")) != partial:
                flag("partial_flag_mismatch", index)
            suppressed_rows = [
                row for row in rows
                if isinstance(row, dict) and row.get(
                    "status") in (
                    "suppressed_quiet_named",
                    "duplicate_suppressed_named",
                    "cooldown_suppressed_named")]
            if not event_names:
                expected_states = {"suppressed_quiet_named"}
            elif handed_rows and not_handed:
                expected_states = {"partial_delivery_named"}
            elif handed_rows:
                expected_states = {
                    "handed_to_sender_seam_named"}
            elif dead_channels and len(dead_channels) \
                    == len(rows):
                expected_states = {"dead_letter_named"}
            elif suppressed_rows and len(suppressed_rows) \
                    == len(rows):
                expected_states = {
                    "cooldown_suppressed_named",
                    "duplicate_suppressed_named"}
            elif authorized is False:
                expected_states = {
                    "encoded_not_authorized_named"}
            else:
                expected_states = {
                    "encoded_no_sender_injected_named",
                    "no_handoff_named"}
            for claimed_state in (
                    item.get("delivery_state"),
                    receipt.get("delivery_state")):
                if claimed_state is not None and \
                        claimed_state not in expected_states:
                    flag("delivery_state_mismatch", index,
                         detail="claimed "
                                f"{claimed_state}")
                    break
    for dedupe_key, sequence in attempts_by_dedupe.items():
        seen_attempts: set = set()
        ordered = [entry[1] for entry in sequence]
        for entry_index, attempt, channel, _st in sequence:
            if attempt in seen_attempts:
                flag("attempt_replay", entry_index, channel)
            seen_attempts.add(attempt)
        if ordered != sorted(ordered) or (
                ordered and max(ordered)
                - min(ordered) + 1 != len(set(ordered))):
            flag("attempt_sequence_gap",
                 sequence[0][0], sequence[0][2])
    for pending in retry_pending:
        dedupe_key = pending["dedupe_key"]
        not_before = pending["not_before_epoch"]
        if not isinstance(not_before, (int, float)):
            continue
        later = [entry for entry in
                 attempts_by_dedupe.get(dedupe_key, [])
                 if entry[0] > pending["receipt_index"]]
        if as_of >= not_before and not later:
            counts["retry_overdue"] += 1
            flag("retry_overdue_unattempted",
                 pending["receipt_index"],
                 pending["channel"])
    severity_counts = {"critical": 0, "major": 0, "info": 0}
    for finding in findings:
        severity_counts[finding["severity"]] += 1
    valid = severity_counts["critical"] == 0 \
        and severity_counts["major"] == 0
    verdict = ("invalid" if severity_counts["critical"]
               else "attention" if severity_counts["major"]
               else "clean")
    audit_digest = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "finding_codes": [f["code"] for f in findings],
        "severity_counts": severity_counts,
        "counts": counts, "valid": valid,
        "cooldown_s": cooldown, "as_of_epoch": as_of})
    audit_receipt_verified = None
    if audit_receipt_obj is not None:
        supplied = _audit_receipt_of(audit_receipt_obj)
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected_audit = _canonical_hash({
            "audited_receipt_hashes":
                supplied.get("audited_receipt_hashes"),
            "prior_delivery_hash":
                supplied.get("prior_delivery_hash"),
            "audit_watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_receipt_hash": supplied.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash"),
            "audit_digest": supplied.get("audit_digest"),
            "valid": supplied.get("valid"),
            "verdict": supplied.get("verdict")})
        audit_receipt_verified = bool(
            supplied.get("receipt_hash")
            and expected_audit == supplied["receipt_hash"])
        if not audit_receipt_verified:
            flag("audit_receipt_hash_mismatch",
                 detail="supplied audit receipt hash does "
                        "not recompute")
        elif items and (
                supplied.get("audited_receipt_hashes")
                != audited_hashes
                or supplied.get("audit_digest")
                != audit_digest):
            audit_receipt_verified = False
            flag("audit_receipt_binding_mismatch",
                 detail="audit receipt binds different "
                        "receipts/digest than supplied")
        if findings and findings[-1]["code"] in (
                "audit_receipt_hash_mismatch",
                "audit_receipt_binding_mismatch"):
            severity_counts["critical"] += 1
            valid = False
            verdict = "invalid"
    codes = sorted({f["code"] for f in findings})
    digest = _audit_escape(
        f"Audit-watch delivery audit-watch delivery "
        f"audit-watch delivery audit-watch delivery "
        f"audit-watch delivery audit: {verdict}; "
        f"{counts['receipts']} receipts, "
        f"{counts['channel_rows']} channel rows "
        f"(acked={counts['acked']} "
        f"received={counts['received']} "
        f"handed_off={counts['handed_off']} "
        f"encoded={counts['encoded']} "
        f"nack={counts['nack']} "
        f"dead_letters={counts['dead_letters']} "
        f"retry_pending={counts['retry_pending']} "
        f"retry_overdue={counts['retry_overdue']} "
        f"partial={counts['partial_receipts']}); "
        f"findings critical={severity_counts['critical']} "
        f"major={severity_counts['major']} "
        f"info={severity_counts['info']}"
        + (f" [{','.join(codes)}]" if codes else "")
        + f"; chain head "
          f"{str(audited_hashes[-1])[:12] if audited_hashes else 'none'}"
          f"; digest {audit_digest[:12]}; ack is not "
          "fixed; fixture is never live; receipt-only, "
          "no external send claimed.", 800)
    audit_receipt = {
        "receipt_version": 1,
        "kind": "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_"
                "receipt",
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict,
        "severity_counts": severity_counts,
        "finding_codes": codes,
        "counts": counts,
        "cooldown_s": cooldown,
        "as_of_epoch": as_of,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    audit_receipt["receipt_hash"] = _canonical_hash({
        "audited_receipt_hashes": audited_hashes,
        "prior_delivery_hash": prior_head,
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
                watch_hash,
        "audit_digest": audit_digest,
        "valid": valid, "verdict": verdict})
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit",
        "valid": valid, "verdict": verdict,
        "findings": findings, "finding_codes": codes,
        "finding_vocabulary":
            list(AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS),
        "severity_counts": severity_counts,
        "completeness": counts,
        "chain": {"receipts": len(items),
                  "head_hash": (audited_hashes[-1]
                                if audited_hashes
                                else None),
                  "anchored_to_prior": prior_head
                  is not None,
                  "prior_delivery_hash": prior_head},
        "dead_letters": dead_letters,
        "retry_pending": retry_pending,
        "audit_digest": audit_digest,
        "digest": digest,
        "audit_receipt_verified": audit_receipt_verified,
        "delivery": _WATCH_DELIVERY,
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": audit_receipt,
        "coverage_note": (
            "read-only audit over caller-owned PR #303 "
            "audit-watch delivery receipts: chain/channel/dedupe hashes "
            "are recomputed exactly as the delivery seam "
            "issued them, ack/nack/partial/retry/"
            "dead-letter completeness and dedupe/cooldown "
            "violations are named from a closed vocabulary, "
            "and fixture-as-live claims are critical; no "
            "sender is called, no socket opened, nothing "
            "persisted, and even a clean verdict proves "
            "only that the receipts are internally "
            "consistent under unkeyed sha256 -- not "
            "authenticity, not that any far side received "
            "anything, and never that the underlying "
            "audit findings are fixed"),
        "provenance": _awdawdawdawd_audit_prov(
            "hash-chain recomputation over caller-owned "
            "PR #303 audit-watch delivery receipts; "
            "receipt-only, "
            "no external send")}


# --- Transit PR #320 audit-watch delivery audit watch --
# Audit watch over PR #320 audit receipts (stacked on
# PR #320): sealed hashed thresholds, caller-owned
# previous receipt hash-verified strict, nine closed
# events over finding-code and count deltas, current
# audit supplied or derived by re-running the PR #320
# audit, below-threshold verdict/chain/receipt-count
# movement named, movement/rung-down/sender-not-
# injected completeness counts carried, verify
# re-derives, receipt-only. MEM_READ pure read: no
# sender consulted, no socket, nothing persisted, no
# scheduler or external send claimed, endpoint GET
# pure-read (delivery POST-only preserved). Fixture
# claimed live is critical every poll and never live;
# ack never means the underlying findings are fixed.
# Unkeyed sha256 is consistency, not authenticity.
AWDAWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS = AUDIT_WATCH_EVENTS
_AWDAWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS = (
    "receipts", "bare_receipts", "channel_rows", "acked",
    "received", "handed_off", "encoded", "nack",
    "duplicate_suppressed", "cooldown_suppressed",
    "quiet_suppressed", "partial_receipts", "dead_letters",
    "retry_pending", "retry_overdue", "fixture_receipts",
    "below_threshold_movement_named", "rung_down_named",
    "sender_not_injected_named",
)
_AWDAWDAWDAWD_AUDIT_FIXTURE_CODES = frozenset({
    "fixture_sender_claimed_live",
    "external_claim_flag_true",
    "fixture_as_live_not_named",
})
_AWDAWDAWDAWD_AUDIT_WATCH_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_watch_receipt")
_AWDAWDAWDAWD_AUDIT_KIND = (
    "transit_reroute_watch_delivery_audit_watch_delivery_"
    "audit_watch_delivery_audit_watch_delivery_audit_watch_"
    "delivery_audit_watch_delivery_audit_receipt")


def _awdawdawdawd_audit_watch_prov(note: str) -> dict[str, Any]:
    return {"organ": "route_place_chem",
            "action": "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit_"
                      "watch_delivery_audit_watch_delivery_"
                      "audit_watch",
            "source": _SOURCES[
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch"],
            "note": note}


def _awdawdawdawd_audit_finding_severity(code: str) -> str:
    if code in _AWDAWDAWDAWD_AUDIT_CRITICAL:
        return "critical"
    if code in _AWDAWDAWDAWD_AUDIT_INFO:
        return "info"
    return "major"


def _awdawdawdawd_audit_receipt_expected(receipt: dict) -> str:
    return _canonical_hash({
        "audited_receipt_hashes":
            receipt.get("audited_receipt_hashes"),
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash"),
        "audit_digest": receipt.get("audit_digest"),
        "valid": receipt.get("valid"),
        "verdict": receipt.get("verdict")})


def _awdawdawdawd_audit_snapshot(receipt: Any) -> tuple:
    """(snapshot_or_None, error_name_or_None). Normalise a
    hash-verified PR #320 audit receipt into
    the comparable snapshot: finding codes with severities,
    severity/count totals, ack rate over handed-off rows,
    dead letters, fixture flag, chain head. Anything
    structurally unusable or inconsistent with the closed
    finding vocabulary is a named error, never repaired or
    defaulted upward."""
    if not isinstance(receipt, dict):
        return None, "audit_receipt_not_object"
    if receipt.get("kind") not in (None, _AWDAWDAWDAWD_AUDIT_KIND):
        return None, "audit_receipt_kind_mismatch"
    if receipt.get("receipt_version") not in (None, 1):
        return None, "audit_receipt_version_unsupported"
    if not receipt.get("receipt_hash"):
        return None, "audit_receipt_hash_missing"
    if _awdawdawdawd_audit_receipt_expected(receipt) != \
            receipt["receipt_hash"]:
        return None, "audit_receipt_hash_mismatch"
    codes = receipt.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(not isinstance(c, str) for c in codes):
        return None, "audit_finding_codes_unusable"
    if len(set(codes)) != len(codes):
        return None, "audit_finding_codes_duplicated"
    if any(c not in AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS
           for c in codes):
        return None, "audit_finding_code_outside_vocabulary"
    codes = sorted(codes)
    severities = {c: _awdawdawdawd_audit_finding_severity(c)
                  for c in codes}
    severity_counts = receipt.get("severity_counts")
    if not isinstance(severity_counts, dict):
        return None, "audit_severity_counts_unusable"
    normalised_severity = {}
    for severity in _AUDIT_WATCH_SEVERITIES:
        value = severity_counts.get(severity)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_severity_counts_unusable"
        derived = sum(1 for s in severities.values()
                      if s == severity)
        if value < derived:
            return None, \
                "audit_severity_counts_inconsistent"
        normalised_severity[severity] = value
    verdict = receipt.get("verdict")
    valid = receipt.get("valid")
    expected_verdict = (
        "invalid" if normalised_severity["critical"]
        else "attention" if normalised_severity["major"]
        else "clean")
    if verdict != expected_verdict or valid is not (
            expected_verdict == "clean"):
        return None, "audit_verdict_inconsistent"
    counts_raw = receipt.get("counts")
    if not isinstance(counts_raw, dict):
        return None, "audit_counts_unusable"
    counts = {}
    for field in _AWDAWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS:
        value = counts_raw.get(field, 0)
        if isinstance(value, bool) or \
                not isinstance(value, int) or \
                not 0 <= value <= MAX_AUDIT_WATCH_COUNT:
            return None, "audit_counts_unusable"
        counts[field] = value
    if counts["acked"] + counts["received"] + \
            counts["handed_off"] + counts["encoded"] > \
            counts["channel_rows"]:
        return None, "audit_counts_inconsistent"
    audited = receipt.get("audited_receipt_hashes")
    if not isinstance(audited, list) or \
            len(audited) > MAX_AUDIT_RECEIPTS or \
            any(h is not None and not isinstance(h, str)
                for h in audited):
        return None, "audit_audited_hashes_unusable"
    denominator = counts["acked"] + counts["received"] + \
        counts["handed_off"]
    ack_rate = (round(counts["acked"] / denominator, 6)
                if denominator else None)
    ack_rate_rows = (
        round(counts["acked"] / counts["channel_rows"], 6)
        if counts["channel_rows"] else None)
    return {
        "audit_receipt_hash": receipt["receipt_hash"],
        "audit_digest": receipt.get("audit_digest"),
        "audited_receipt_hashes": audited,
        "chain_head_hash": audited[-1] if audited else None,
        "prior_delivery_hash":
            receipt.get("prior_delivery_hash"),
        "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt_hash":
            receipt.get(
                "audit_watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_receipt_hash"),
        "valid": valid, "verdict": verdict,
        "severity_counts": normalised_severity,
        "finding_codes": codes,
        "finding_severities": severities,
        "counts": counts,
        "dead_letters": counts["dead_letters"],
        "ack_rate": ack_rate,
        "ack_rate_denominator_named": denominator,
        "ack_rate_of_channel_rows": ack_rate_rows,
        "ack_rate_unknown_named": ack_rate is None,
        "fixture_as_live_named": bool(
            _AWDAWDAWDAWD_AUDIT_FIXTURE_CODES & set(codes)),
        "ack_claimed_fixed_named":
            "ack_claimed_fixed" in codes,
        "cooldown_s": receipt.get("cooldown_s"),
        "as_of_epoch": receipt.get("as_of_epoch"),
    }, None


def _validate_awdawdawdawd_audit_snapshot(snapshot: Any) -> dict | None:
    """None when a carried snapshot is structurally usable,
    else the bad_input refusal. Snapshots ride inside a
    hash-verified receipt, but shape and internal
    consistency are still checked named before any
    comparison trusts a field."""
    if not isinstance(snapshot, dict):
        return _bad("previous audit-watch delivery audit "
                    "watch snapshot must be an object or "
                    "null")
    codes = snapshot.get("finding_codes")
    if not isinstance(codes, list) or \
            len(codes) > MAX_AUDIT_WATCH_FINDINGS or \
            any(c not in AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS
                for c in codes):
        return _bad("previous snapshot finding_codes "
                    "outside the closed vocabulary "
                    "(refused named)")
    counts = snapshot.get("counts")
    if not isinstance(counts, dict) or any(
            isinstance(counts.get(f, 0), bool) or
            not isinstance(counts.get(f, 0), int) or
            not 0 <= counts.get(f, 0) <= MAX_AUDIT_WATCH_COUNT
            for f in _AWDAWDAWDAWD_AUDIT_WATCH_COUNT_FIELDS):
        return _bad("previous snapshot counts unusable "
                    "(refused named)")
    if snapshot.get("dead_letters") != \
            counts.get("dead_letters", 0):
        return _bad("previous snapshot dead_letters "
                    "inconsistent with counts (refused "
                    "named)")
    rate = snapshot.get("ack_rate")
    if rate is not None and (
            isinstance(rate, bool) or
            not isinstance(rate, (int, float)) or
            not 0 <= rate <= 1):
        return _bad("previous snapshot ack_rate must be "
                    "0..1 or null (refused named)")
    denominator = counts.get("acked", 0) + \
        counts.get("received", 0) + \
        counts.get("handed_off", 0)
    expected_rate = (
        round(counts.get("acked", 0) / denominator, 6)
        if denominator else None)
    if rate != expected_rate:
        return _bad("previous snapshot ack_rate "
                    "inconsistent with counts (refused "
                    "named)")
    if snapshot.get("fixture_as_live_named") is not bool(
            _AWDAWDAWDAWD_AUDIT_FIXTURE_CODES & set(codes)):
        return _bad("previous snapshot fixture flag "
                    "inconsistent with finding codes "
                    "(refused named)")
    if snapshot.get("ack_claimed_fixed_named") is not (
            "ack_claimed_fixed" in codes):
        return _bad("previous snapshot ack-claimed-fixed "
                    "flag inconsistent with finding codes "
                    "(refused named; ack is never fixed)")
    if snapshot.get("verdict") not in (
            "clean", "attention", "invalid"):
        return _bad("previous snapshot verdict outside "
                    "clean|attention|invalid (refused "
                    "named)")
    return None


def _parse_previous_awdawdawdawd_audit_watch(previous: Any) -> tuple:
    """(snapshot, previous_hash, previous_spec, present,
    previous_rung_down, previous_kind, error). Accepts a
    whole audit-watch delivery audit-watch delivery audit watch result/receipt,
    or a whole audit-watch delivery audit result / bare
    audit receipt (baseline snapshot), dict or JSON string.
    Hash verification is strict: tampered caller state is
    refused named, never compared unverified."""
    absent = (None, None, None, False, False, None, None)
    if previous is None or (isinstance(previous, str)
                            and not previous.strip()):
        return absent
    obj, error = _parse_audit_input(
        "previous_audit_watch", previous)
    if error:
        return (None, None, None, True, False, None, error)
    if not isinstance(obj, dict):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch must be an object or JSON "
            "string carrying an audit-watch delivery audit "
            "watch receipt/result or an audit receipt/"
            "result"))
    previous_hash = _canonical_hash(obj)
    receipt = obj.get("receipt") if obj.get("action") in (
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch",
        "transit_reroute_watch_delivery_audit_watch_"
        "delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit") else obj
    if not isinstance(receipt, dict) or \
            not receipt.get("receipt_hash"):
        return (None, None, None, True, False, None, _bad(
            "previous_audit_watch carries no receipt_hash: "
            "pass the prior watch receipt/result or a prior "
            "audit receipt/result"))
    kind = receipt.get("kind")
    if kind == _AWDAWDAWDAWD_AUDIT_WATCH_KIND or (
            "snapshot" in receipt
            and kind != _AWDAWDAWDAWD_AUDIT_KIND):
        expected = _canonical_hash({
            "spec": receipt.get("spec"),
            "previous_hash": receipt.get("previous_hash"),
            "snapshot": receipt.get("snapshot"),
            "event_names": receipt.get("event_names")})
        if expected != receipt["receipt_hash"]:
            return (None, None, None, True, False, None,
                    _bad(
                        "previous audit-watch delivery "
                        "audit watch receipt hash mismatch: "
                        "the receipt does not bind its "
                        "spec/previous/snapshot/events "
                        "(tampered or mismatched state "
                        "refused named)"))
        snapshot = receipt.get("snapshot")
        rung_down = bool(receipt.get("rung_down_named"))
        if isinstance(snapshot, dict) and snapshot.get(
                "rung_down_named"):
            snapshot = snapshot.get("carried_snapshot")
            rung_down = True
        if snapshot is not None:
            snap_error = _validate_awdawdawdawd_audit_snapshot(
                snapshot)
            if snap_error:
                return (None, None, None, True, False, None,
                        snap_error)
        return (snapshot, previous_hash,
                receipt.get("spec"), True, rung_down,
                "audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_receipt",
                None)
    snapshot, snap_name = _awdawdawdawd_audit_snapshot(receipt)
    if snapshot is None:
        return (None, None, None, True, False, None, _bad(
            "previous audit receipt refused named: "
            f"{snap_name} (previous state is hash-verified "
            "strictly, never compared unverified)"))
    return (snapshot, previous_hash, None, True, False,
            "audit_receipt_baseline", None)


def _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
        audit_result: Any, previous_audit_watch: Any,
        audit_watch_receipt: Any, delivery_receipts: Any,
        prior_delivery: Any, audit_watch_result: Any,
        audit_cooldown_s: Any, audit_as_of_epoch: Any,
        label: Any, ack_floor: Any, ack_drop: Any,
        dead_growth: Any, severities: Any,
        now: float) -> dict[str, Any]:
    spec, error = _audit_watch_spec(
        label, ack_floor, ack_drop, dead_growth, severities)
    if error:
        return error
    thresholds = spec["thresholds"]
    parsed = {}
    for name, value in (
            ("audit_result", audit_result),
            ("previous_audit_watch", previous_audit_watch),
            ("audit_watch_receipt", audit_watch_receipt)):
        obj, parse_error = _parse_audit_input(name, value)
        if parse_error:
            return parse_error
        parsed[name] = obj
    # Secret-shaped input is refused by path before any
    # comparison, event, digest, or receipt can carry a
    # credential; the value is never echoed.
    for name, obj in list(parsed.items()) + [
            ("delivery_receipts", delivery_receipts),
            ("prior_delivery", prior_delivery),
            ("audit_watch_result", audit_watch_result)]:
        if obj in (None, ""):
            continue
        probe = obj
        if isinstance(obj, str):
            try:
                probe = json.loads(obj)
            except ValueError:
                probe = obj
        secret = _secret_shaped(probe, name)
        if secret:
            return _bad(
                f"secret-shaped input at {secret}: audit "
                "watch refuses to compare, echo, or "
                "receipt a credential (nothing compared)")
    (prev_snapshot, previous_hash, prev_spec, present,
     prev_rung_down, previous_kind, error) = \
        _parse_previous_awdawdawdawd_audit_watch(previous_audit_watch)
    if error:
        return error
    # Current snapshot: supplied audit result/receipt
    # (hash-verified) or derived by re-running the audit
    # over delivery_receipts. Failure to derive is the
    # named rung_down event, not a refusal and never
    # no_change; no current input at all is bad_input
    # unless this is a verify-only call.
    current = None
    rung_error = None
    current_source = None
    derived_audit = None
    if parsed["audit_result"] is not None:
        current_source = "audit_result_supplied"
        receipt = _audit_receipt_of(parsed["audit_result"])
        current, rung_error = _awdawdawdawd_audit_snapshot(receipt)
        if current is not None and isinstance(
                parsed["audit_result"], dict) and \
                parsed["audit_result"].get("action") == \
                "transit_reroute_watch_delivery_audit_" \
                "watch_delivery_audit_watch_delivery_" \
                "audit_watch_delivery_audit_watch_" \
                "delivery_audit_watch_delivery_audit" and (
                sorted(parsed["audit_result"].get(
                    "finding_codes") or [])
                != current["finding_codes"]
                or parsed["audit_result"].get("verdict")
                != current["verdict"]
                or parsed["audit_result"].get("valid")
                != current["valid"]):
            current, rung_error = None, \
                "audit_result_receipt_mismatch"
    elif delivery_receipts not in (None, ""):
        current_source = "derived_from_delivery_receipts"
        derived_audit = \
            _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
                delivery_receipts, prior_delivery,
                audit_watch_result, "", audit_cooldown_s,
                audit_as_of_epoch, now)
        if not derived_audit.get("ok"):
            rung_error = (
                "audit_derivation_failed_named: "
                + str(derived_audit.get("error_kind")
                      or "rung_failed"))
        else:
            current, rung_error = _awdawdawdawd_audit_snapshot(
                derived_audit["receipt"])
    elif parsed["audit_watch_receipt"] is None:
        return _bad(
            "audit_result or delivery_receipts is required: "
            "the current audit to watch (or an "
            "audit_watch_receipt to verify)")
    else:
        current_source = "verify_only_named"
    events: list[dict[str, Any]] = []

    def emit(name: str, **detail: Any) -> None:
        assert name in \
            AWDAWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS, name
        events.append({
            "event": name, **detail,
            "provenance": _awdawdawdawd_audit_watch_prov(
                "change comparison over caller-owned "
                "previous audit state vs this poll")})

    below = {"new_findings_below_severity_named": [],
             "dead_letter_delta_named": None,
             "ack_rate_delta_named": None,
             "verdict_transition_named": None,
             "chain_head_changed_named": None,
             "receipt_count_delta_named": None}
    if rung_error is not None:
        emit("rung_down", error=rung_error,
             current_source=current_source,
             comparison_claimed_named=False,
             previous_snapshot_carried_named=(
                 prev_snapshot is not None),
             previous_verdict_named=(
                 (prev_snapshot or {}).get("verdict")))
        snapshot = {
            "rung_down_named": True,
            "rung_error_named": rung_error,
            "carried_snapshot": prev_snapshot}
    elif current is None:
        snapshot = None
    else:
        snapshot = current
        fixture_now = current["fixture_as_live_named"]
        ack_rate = current["ack_rate"]
        floor_breach = bool(
            thresholds["ack_rate_floor"] > 0
            and ack_rate is not None
            and ack_rate < thresholds["ack_rate_floor"])
        if not present or prev_snapshot is None:
            if prev_rung_down:
                emit("recovered",
                     detail="previous poll was rung_down; "
                            "this poll derived a "
                            "hash-verified audit snapshot",
                     current_verdict=current["verdict"])
            else:
                emit("baseline",
                     detail="no comparable previous audit "
                            "snapshot; this receipt is the "
                            "baseline the caller stores",
                     previous_present_named=present,
                     current_verdict=current["verdict"],
                     current_finding_codes=
                     current["finding_codes"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWDAWDAWD_AUDIT_FIXTURE_CODES
                         & set(current["finding_codes"])),
                     previously_present_named=False,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "never treated as live "
                            "delivery")
            if floor_breach:
                emit("ack_rate_drop",
                     triggers_named=["ack_rate_floor"],
                     previous_ack_rate=None,
                     current_ack_rate=ack_rate,
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"])
        else:
            prev_codes = set(prev_snapshot["finding_codes"])
            curr_codes = set(current["finding_codes"])
            new_codes = sorted(curr_codes - prev_codes)
            resolved_codes = sorted(prev_codes - curr_codes)
            firing_new = [
                c for c in new_codes
                if current["finding_severities"][c]
                in thresholds["new_finding_severities"]]
            below["new_findings_below_severity_named"] = [
                c for c in new_codes
                if c not in firing_new]
            dead_delta = current["dead_letters"] - int(
                (prev_snapshot.get("counts") or {}).get(
                    "dead_letters", 0))
            below["dead_letter_delta_named"] = dead_delta
            prev_rate = prev_snapshot.get("ack_rate")
            ack_delta = (
                round(prev_rate - ack_rate, 6)
                if prev_rate is not None
                and ack_rate is not None else None)
            below["ack_rate_delta_named"] = ack_delta
            below["verdict_transition_named"] = (
                None if prev_snapshot.get("verdict")
                == current.get("verdict") else
                str(prev_snapshot.get("verdict")) + "->"
                + str(current.get("verdict")))
            below["chain_head_changed_named"] = (
                prev_snapshot.get("chain_head_hash")
                != current.get("chain_head_hash"))
            below["receipt_count_delta_named"] = (
                (current.get("counts") or {}).get(
                    "receipts", 0)
                - (prev_snapshot.get("counts") or {}).get(
                    "receipts", 0))
            prev_fixture = bool(
                _AWDAWDAWDAWD_AUDIT_FIXTURE_CODES & prev_codes)
            recovered_reasons = []
            if prev_rung_down:
                recovered_reasons.append(
                    "previous_rung_down")
            if prev_snapshot.get("verdict") != "clean" \
                    and current["verdict"] == "clean":
                recovered_reasons.append(
                    "verdict_clean_after_"
                    + str(prev_snapshot.get("verdict")))
            if prev_fixture and not fixture_now:
                recovered_reasons.append(
                    "fixture_as_live_cleared")
            if recovered_reasons:
                emit("recovered",
                     reasons_named=recovered_reasons,
                     previous_verdict=
                     prev_snapshot.get("verdict"),
                     current_verdict=current["verdict"])
            if fixture_now:
                emit("fixture_as_live",
                     finding_codes=sorted(
                         _AWDAWDAWDAWD_AUDIT_FIXTURE_CODES
                         & curr_codes),
                     previously_present_named=prev_fixture,
                     detail="fixture/external claim flags "
                            "present in the current audit; "
                            "alarmed every poll while "
                            "present, never live delivery")
            if firing_new:
                emit("new_finding",
                     finding_codes=firing_new,
                     finding_severities={
                         c: current["finding_severities"][c]
                         for c in firing_new},
                     new_finding_severities=
                     thresholds["new_finding_severities"])
            if resolved_codes:
                emit("finding_resolved",
                     finding_codes=resolved_codes)
            if dead_delta >= \
                    thresholds["dead_letter_growth"]:
                emit("dead_letter_growth",
                     previous_dead_letters=int(
                         (prev_snapshot.get("counts")
                          or {}).get("dead_letters", 0)),
                     current_dead_letters=
                     current["dead_letters"],
                     dead_letter_delta=dead_delta,
                     dead_letter_growth_threshold=
                     thresholds["dead_letter_growth"])
            drop_fires = bool(
                ack_delta is not None and ack_delta > 0
                and ack_delta >= thresholds["ack_rate_drop"])
            if drop_fires or floor_breach:
                emit("ack_rate_drop",
                     triggers_named=[
                         name for name, fired in (
                             ("ack_rate_drop", drop_fires),
                             ("ack_rate_floor", floor_breach))
                         if fired],
                     previous_ack_rate=prev_rate,
                     current_ack_rate=ack_rate,
                     ack_rate_delta=ack_delta,
                     ack_rate_drop_threshold=
                     thresholds["ack_rate_drop"],
                     ack_rate_floor=
                     thresholds["ack_rate_floor"],
                     ack_rate_denominator_named=
                     current["ack_rate_denominator_named"],
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
            if not events:
                emit("no_change",
                     current_verdict=current["verdict"],
                     finding_codes_unchanged_named=(
                         prev_codes == curr_codes),
                     audit_receipt_hash=
                     current["audit_receipt_hash"],
                     below_threshold_named=dict(below),
                     ack_rate_unknown_named=
                     current["ack_rate_unknown_named"])
    event_names = [e["event"] for e in events]
    receipt = {
        "receipt_version": 1,
        "kind": _AWDAWDAWDAWD_AUDIT_WATCH_KIND,
        "spec": spec,
        "previous_hash": previous_hash,
        "previous_kind_named": previous_kind,
        "snapshot": snapshot,
        "event_names": event_names,
        "rung_down_named": rung_error is not None,
        "current_source_named": current_source,
        "issued_at_epoch": now,
        "delivery": _WATCH_DELIVERY,
        "watch_state_owner": "caller",
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False}
    receipt["receipt_hash"] = _canonical_hash({
        "spec": spec, "previous_hash": previous_hash,
        "snapshot": snapshot, "event_names": event_names})
    # Verify a supplied watch receipt by re-deriving: its
    # hash must recompute AND, when this call carries a
    # current poll, the re-derived spec/previous/snapshot/
    # events must match it exactly. Hash-only verification
    # is reported separately and never upgraded.
    verification = None
    if parsed["audit_watch_receipt"] is not None:
        supplied = _audit_receipt_of(
            parsed["audit_watch_receipt"])
        supplied = supplied if isinstance(
            supplied, dict) else {}
        expected = _canonical_hash({
            "spec": supplied.get("spec"),
            "previous_hash": supplied.get("previous_hash"),
            "snapshot": supplied.get("snapshot"),
            "event_names": supplied.get("event_names")})
        hash_verified = bool(
            supplied.get("receipt_hash")
            and expected == supplied["receipt_hash"])
        rederived = None
        if current is not None or rung_error is not None:
            rederived = bool(
                hash_verified
                and supplied.get("spec") == spec
                and supplied.get("previous_hash")
                == previous_hash
                and supplied.get("snapshot") == snapshot
                and supplied.get("event_names")
                == event_names
                and supplied["receipt_hash"]
                == receipt["receipt_hash"])
        verification = {
            "audit_watch_receipt_hash_verified":
                hash_verified,
            "audit_watch_receipt_rederived_verified":
                rederived,
            "rederive_requires_current_poll_named":
                rederived is None,
            "supplied_receipt_hash":
                supplied.get("receipt_hash"),
            "rederived_receipt_hash":
                receipt["receipt_hash"]}
    spec_changed_keys = []
    if isinstance(prev_spec, dict):
        spec_changed_keys = sorted(
            k for k in set(prev_spec) | set(spec)
            if prev_spec.get(k) != spec.get(k))
    digest = _audit_escape(
        "Audit-watch delivery audit-watch delivery audit watch: "
        + (",".join(event_names) or "verify_only")
        + f"; verdict "
          f"{(current or {}).get('verdict', 'unknown')}"
        + f"; findings "
          f"{len((current or {}).get('finding_codes') or [])}"
        + f"; dead_letters "
          f"{(current or {}).get('dead_letters', 'unknown')}"
        + f"; ack_rate "
          f"{(current or {}).get('ack_rate', 'unknown')}"
        + "; ack is not fixed; fixture is never live; "
          "receipt-only, no external send claimed.")
    return {
        "ok": True,
        "action": "transit_reroute_watch_delivery_audit_"
                  "watch_delivery_audit_watch_delivery_"
                  "audit_watch_delivery_audit_watch_"
                  "delivery_audit_watch_delivery_audit_watch",
        "events": events,
        "event_names": event_names,
        "event_vocabulary": list(
            AWDAWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
        "change_detected": event_names not in (
            ["baseline"], ["no_change"], []),
        "spec": spec,
        "spec_changed_named": bool(spec_changed_keys),
        "spec_changed_keys": spec_changed_keys,
        "previous_present_named": present,
        "previous_kind_named": previous_kind,
        "previous_hash": previous_hash,
        "previous_snapshot": prev_snapshot,
        "current_snapshot": current,
        "current_source_named": current_source,
        "derived_audit": derived_audit,
        "below_threshold_named": below,
        "rung_down_named": rung_error is not None,
        "rung_error_named": rung_error,
        "verification": verification,
        "digest": digest,
        "delivery": _WATCH_DELIVERY,
        "watch_state": {
            "owner": "caller",
            "persistence_claimed": False,
            "note": "the organ stores no audit-watch "
                    "state; the caller persists receipt "
                    "and passes it as previous_audit_watch "
                    "on the next poll. No external send "
                    "was made or is claimed"},
        "external_send_claimed": False,
        "live_delivery_claimed": False,
        "scheduler_claimed": False,
        "persistence_claimed": False,
        "receipt": receipt,
        "coverage_note": (
            "one audit poll compared against caller-owned "
            "previous audit state under hashed thresholds: "
            "new/resolved findings, dead-letter growth, "
            "ack-rate drop/floor, fixture-as-live, "
            "recovery, and rung-down are named from a "
            "closed vocabulary; a clean/no_change poll "
            "proves only that the supplied audit receipts "
            "are internally consistent under unkeyed "
            "sha256 and unchanged at threshold — never "
            "authenticity, never that any far side "
            "received anything, never that the underlying "
            "audit findings are fixed, and no sender, "
            "socket, scheduler, or persistence is "
            "claimed"),
        "provenance": _awdawdawdawd_audit_watch_prov(
            "hash-verified audit snapshot comparison over "
            "caller-owned state; receipt-only, MEM_READ, "
            "no external send")}

def parse_ask(text: str) -> dict[str, Any]:
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if low in ("atlas lab status", "route place chem status"):
        return {"action": "status"}
    if low in ("atlas lab sources", "list atlas lab sources"):
        return {"action": "sources"}
    m = re.search(r"convert\s+(-?[\d.]+)\s+(\S+)\s+to\s+(\S+)$", low)
    if m:
        return {"action": "convert", "value": float(m.group(1)),
                "from_unit": m.group(2), "to_unit": m.group(3)}
    m = re.search(r"molar mass (?:of\s+)?([A-Za-z0-9().·]+)$", t)
    if m:
        return {"action": "molar_mass", "formula": m.group(1)}
    m = re.search(r"constant\s+(.+)$", low)
    if m:
        return {"action": "constants",
                "query": m.group(1).strip().replace(" ", "_")}
    m = re.search(r"element\s+(.+)$", low)
    if m:
        return {"action": "element", "query": m.group(1).strip()}
    m = re.search(r"compound\s+(.+)$", low)
    if m:
        return {"action": "compound", "query": m.group(1).strip()}
    m = re.search(r"compounds? with formula\s+([A-Za-z0-9]+)$", t)
    if m:
        return {"action": "formula", "formula": m.group(1)}
    coord = re.findall(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", t)
    profile = "car"
    for word, prof in (("walk", "foot"), ("foot", "foot"),
                       ("bike", "bike"), ("cycl", "bike")):
        if word in low:
            profile = prof
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"(?:audit[-\s]watch\s+delivery\s+){4}"
        r"audit[-\s]watch\s+delivery\s+audit"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit_watch"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+)?audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery"
        r"(?:\s+(?:receipts?|chain|audit))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery_audit"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+)?audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery"
        r"(?:\s+(?:receipts?|chain|audit))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+)?audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch\s+delivery"
        r"(?:\s+(?:receipts?|chain|audit))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+)?audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery"
        r"(?:\s+(?:receipts?|chain|audit))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit"}
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"(?:audit[-\s]watch\s+delivery\s+audit[-\s]watch\s+"
        r"delivery\s+audit[-\s]watch\s+delivery\s+"
        r"audit[-\s]watch\s+delivery\s+audit[-\s]watch|"
        r"watch\s+audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch)"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch"}
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"(?:audit[-\s]watch\s+delivery\s+audit[-\s]watch\s+"
        r"delivery\s+audit[-\s]watch\s+delivery\s+"
        r"audit[-\s]watch|"
        r"watch\s+audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+watch)"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch"}
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"(?:audit[-\s]watch\s+delivery\s+audit[-\s]watch\s+"
        r"delivery\s+audit|watch\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch\s+delivery\s+audit)"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch"}
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"audit[-\s]watch\s+delivery\s+audit"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+)?audit\s+watch\s+"
        r"delivery(?:\s+(?:receipts?|chain|audit))?$",
        t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit"}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?"
        r"(?:audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+"
        r"watch\s+delivery\s+audit\s+watch|watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+"
        r"watch\s+delivery\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch\s+delivery\s+audit\s+watch)"
        r"(?:\s+alerts?)?\s+to\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?"
        r"(?:audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+"
        r"watch|watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch\s+delivery\s+audit\s+"
        r"watch\s+delivery\s+audit\s+watch)"
        r"(?:\s+alerts?)?\s+to\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?"
        r"(?:audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch|watch\s+delivery\s+"
        r"audit\s+watch\s+delivery\s+audit\s+watch\s+"
        r"delivery\s+audit\s+watch)"
        r"(?:\s+alerts?)?\s+to\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+audit\s+watch\s+delivery\s+"
        r"audit\s+watch|audit\s+watch\s+delivery\s+audit\s+"
        r"watch|delivery\s+audit\s+watch\s+delivery\s+audit\s+"
        r"watch)"
        r"(?:\s+(?:alerts?|updates?|events?))?\s+"
        r"(?:to|via|on)\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?"
        r"(?:watch\s+delivery\s+audit\s+watch|"
        r"delivery\s+audit\s+watch|audit\s+watch)"
        r"(?:\s+(?:alerts?|updates?|events?))?\s+"
        r"(?:to|via|on)\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:watch|monitor)\s+(?:transit\s+)?"
        r"(?:watch\s+)?delivery\s+audit"
        r"(?:\s+(?:receipts?|findings?|watch))?$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit_"
                "watch"}
    m = re.search(
        r"(?:audit|verify)\s+(?:transit\s+)?(?:watch\s+)?"
        r"delivery\s+(?:receipts?|chain|audit)$", t, re.I)
    if m:
        return {"action":
                "transit_reroute_watch_delivery_audit"}
    m = re.search(
        r"(?:deliver|send)\s+(?:transit\s+)?watch\s+"
        r"(?:alerts?|updates?|events?)\s+"
        r"(?:to|via|on)\s+"
        r"(telegram|whatsapp|http|file)$", t, re.I)
    if m:
        return {"action": "transit_reroute_watch_delivery",
                "delivery_channels": m.group(1).lower()}
    m = re.search(
        r"(?:watch|monitor)(?:\s+transit)?\s+"
        r"(?:reroute\s+)?from\s+(.+?)\s+to\s+"
        r"(.+?)(?:\s+(?:avoiding|without|if)\s+"
        r"(?:route|trip|stop)\s+.+)?$", t, re.I)
    if m:
        out = {"action": "transit_reroute_watch",
               "origin": m.group(1).strip(),
               "destination": m.group(2).strip()}
        clause = re.search(
            r"\s+(?:avoiding|without|if)\s+"
            r"(route|trip|stop)\s+(.+)$", t, re.I)
        if clause:
            kind = clause.group(1).lower()
            value = re.sub(r"\s+is cancelled$", "",
                           clause.group(2).strip(),
                           flags=re.I)
            out[{"route": "cancelled_routes",
                 "trip": "cancelled_trips",
                 "stop": "cancelled_stops"}[kind]] = value
            out["destination"] = re.sub(
                r"\s+(?:avoiding|without|if)\s+"
                r"(?:route|trip|stop)\s+.+$", "",
                out["destination"], flags=re.I).strip()
        return out
    m = re.search(
        r"watch\s+route\s+(\S+)\s+from\s+(.+?)\s+to\s+"
        r"(.+)$", t, re.I)
    if m:
        return {"action": "transit_reroute_watch",
                "watched_routes": m.group(1).strip(),
                "origin": m.group(2).strip(),
                "destination": m.group(3).strip()}
    m = re.search(
        r"(?:transit\s+)?(?:reroute|alternative(?:s)?|"
        r"another way)\s+(?:transit\s+)?from\s+(.+?)\s+to\s+"
        r"(.+?)(?:\s+(?:avoiding|without|if)\s+(?:route|trip|"
        r"stop)\s+(.+))?$", t, re.I)
    if m:
        out = {"action": "transit_reroute",
               "origin": m.group(1).strip(),
               "destination": m.group(2).strip()}
        clause = re.search(
            r"\s+(?:avoiding|without|if)\s+"
            r"(route|trip|stop)\s+(.+)$", t, re.I)
        if clause:
            kind = clause.group(1).lower()
            value = clause.group(2).strip()
            value = re.sub(r"\s+is cancelled$", "", value,
                           flags=re.I)
            out[{"route": "cancelled_routes",
                 "trip": "cancelled_trips",
                 "stop": "cancelled_stops"}[kind]] = value
            out["destination"] = re.sub(
                r"\s+(?:avoiding|without|if)\s+"
                r"(?:route|trip|stop)\s+.+$", "",
                out["destination"], flags=re.I).strip()
        return out
    m = re.search(r"(?:transit\s+)?(?:alerts|disruptions) "
                  r"(?:at|for|near)\s+(.+)$", t, re.I)
    if m and not re.search(r"\d+\s*,\s*\d+", m.group(1)):
        return {"action": "transit_alerts",
                "query": m.group(1).strip()}
    m = re.search(r"(?:transit\s+)?vehicles near\s+"
                  r"(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        return {"action": "transit_vehicles",
                "latitude": float(m.group(1)),
                "longitude": float(m.group(2))}
    m = re.search(r"transit trip\s+(\S+)$", t, re.I)
    if m:
        return {"action": "transit_trip",
                "trip_id": m.group(1).strip()}
    m = re.search(r"(?:transit|public transport|train|bus|tram|"
                  r"metro|subway) from\s+(.+?)\s+to\s+(.+)$",
                  t, re.I)
    if m:
        return {"action": "transit_route",
                "origin": m.group(1).strip(),
                "destination": m.group(2).strip()}
    m = re.search(r"(?:next )?departures (?:from|at)\s+(.+)$",
                  t, re.I)
    if m:
        return {"action": "transit_departures",
                "query": m.group(1).strip()}
    m = re.search(r"(?:transit|bus|train|tram) stops near\s+"
                  r"(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        return {"action": "transit_stops",
                "latitude": float(m.group(1)),
                "longitude": float(m.group(2))}
    m = re.search(r"isochrone\s+([\d, ]+?)\s+minutes?\s+"
                  r"(?:by\s+)?(walk|walking|foot|bike|cycling|"
                  r"car|driving)?\s*from\s+"
                  r"(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        prof = {"walk": "foot", "walking": "foot",
                "foot": "foot", "bike": "bike",
                "cycling": "bike", "car": "car",
                "driving": "car"}.get(m.group(2) or "", profile)
        return {"action": "isochrone",
                "contours": m.group(1).replace(" ", ""),
                "profile": prof,
                "latitude": float(m.group(3)),
                "longitude": float(m.group(4))}
    m = re.search(r"what can i reach in\s+(\d+)\s+minutes?\s+"
                  r"(?:by\s+)?(walk|walking|foot|bike|cycling|"
                  r"car|driving)?\s*from\s+"
                  r"(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        prof = {"walk": "foot", "walking": "foot",
                "foot": "foot", "bike": "bike",
                "cycling": "bike", "car": "car",
                "driving": "car"}.get(m.group(2) or "", profile)
        return {"action": "isochrone", "contours": m.group(1),
                "profile": prof,
                "latitude": float(m.group(3)),
                "longitude": float(m.group(4))}
    m = re.search(r"([a-z_ ]+?)\s+(?:reachable\s+)?within\s+"
                  r"(\d+)\s+minutes?\s+"
                  r"(?:by\s+)?(walk|walking|foot|bike|cycling|"
                  r"car|driving)?\s*(?:from|of)\s+"
                  r"(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        cat = m.group(1).strip().replace(" ", "_")
        if cat.endswith("ies"):
            cat = cat[:-3] + "y"
        elif cat.endswith("s"):
            cat = cat[:-1]
        if cat in _PLACE_CATEGORIES:
            prof = {"walk": "foot", "walking": "foot",
                    "foot": "foot", "bike": "bike",
                    "cycling": "bike", "car": "car",
                    "driving": "car"}.get(m.group(3) or "",
                                           profile)
            return {"action": "reachable", "category": cat,
                    "minutes": int(m.group(2)),
                    "profile": prof,
                    "latitude": float(m.group(4)),
                    "longitude": float(m.group(5))}
    m = re.search(r"route from\s+(.+?)\s+to\s+(.+)$", t, re.I)
    if m:
        return {"action": "route", "origin": m.group(1).strip(),
                "destination": m.group(2).strip(),
                "profile": profile}
    if re.search(r"\b(nearest road|snap to road)\b", low) and coord:
        return {"action": "nearest",
                "latitude": float(coord[0][0]),
                "longitude": float(coord[0][1]), "profile": profile}
    m = re.search(r"([a-z_ ]+?)\s+near\s+(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        cat = m.group(1).strip().replace(" ", "_")
        if cat.endswith("ies"):
            cat = cat[:-3] + "y"
        elif cat.endswith("s"):
            cat = cat[:-1]
        if cat in _PLACE_CATEGORIES:
            return {"action": "places", "category": cat,
                    "latitude": float(m.group(2)),
                    "longitude": float(m.group(3))}
    m = re.search(r"what(?:'s| is) at\s+(-?\d+(?:\.\d+)?)\s*,\s*"
                  r"(-?\d+(?:\.\d+)?)", low)
    if m:
        return {"action": "reverse",
                "latitude": float(m.group(1)),
                "longitude": float(m.group(2))}
    m = re.search(r"(?:where is|geocode|find place)\s+(.+)$", t, re.I)
    if m:
        return {"action": "geocode", "query": m.group(1).strip()}
    m = re.search(r"brief (?:for|on)\s+(.+)$", t, re.I)
    if m:
        return {"action": "brief", "query": m.group(1).strip()}
    return _bad("could not parse ask; try 'audit watch "
                "delivery receipts', 'deliver watch "
                "alerts to telegram', 'watch reroute "
                "from Berlin Hauptbahnhof to Alexanderplatz "
                "avoiding route S5', 'reroute from "
                "Berlin Hauptbahnhof to Alexanderplatz "
                "avoiding route S5', 'alerts at Amsterdam "
                "Centraal', 'vehicles near "
                "52.52, 13.405', 'transit from Berlin "
                "Hauptbahnhof to Alexanderplatz', 'departures "
                "from Alexanderplatz', 'isochrone 15,30 minutes "
                "walk from 52.52, 13.405', 'route from Lagos to "
                "Ibadan', 'pharmacies near 6.52, 3.38', 'element "
                "iron', 'compound caffeine', 'molar mass of H2SO4', "
                "'convert 5 miles to km'")


def route_place_chem(action: str = "status", query: str = "",
                     text: str = "", latitude: Any = None,
                     longitude: Any = None, category: str = "",
                     radius_m: Any = 2000, limit: Any = 10,
                     profile: str = "car", points: str = "",
                     origins: str = "", destinations: str = "",
                     origin: str = "", destination: str = "",
                     formula: str = "", value: Any = None,
                     from_unit: str = "", to_unit: str = "",
                     zoom: Any = 14, depart_at: str = "",
                     stop_id: str = "", minutes: Any = 15,
                     contours: str = "", modes: str = "",
                     grid: Any = 9, route_name: str = "",
                     trip_id: str = "",
                     cancelled_trips: Any = "",
                     cancelled_routes: Any = "",
                     cancelled_stops: Any = "",
                     delay_threshold_s: Any = 300,
                     alert_severities: Any = "",
                     alert_effects: Any = "",
                     exclude_disrupted: Any = True,
                     depart_window_end: str = "",
                     watched_routes: Any = "",
                     watched_trips: Any = "",
                     watch_delay_minutes: Any = 10,
                     arrival_slip_minutes: Any = 5,
                     alert_severity_threshold: str = "WARNING",
                     previous: Any = "",
                     watch_result: Any = "",
                     authorize: Any = False,
                     delivery_channels: Any = "",
                     delivery_targets: Any = "",
                     quiet_events: Any = "no_change",
                     deliver_events: Any = "",
                     max_attempts: Any = 3,
                     retry_base_s: Any = 60,
                     delivery_attempt: Any = 1,
                     prior_delivery: Any = "",
                     delivery_receipts: Any = "",
                     delivery_audit_receipt: Any = "",
                     audit_cooldown_s: Any = 0,
                     audit_as_of_epoch: Any = None,
                     audit_result: Any = "",
                     previous_audit_watch: Any = "",
                     audit_watch_receipt: Any = "",
                     audit_watch_label: Any = "",
                     audit_watch_ack_rate_floor: Any = 0,
                     audit_watch_ack_rate_drop: Any = 0.2,
                     audit_watch_dead_letter_growth: Any = 1,
                     audit_watch_finding_severities: Any =
                     "critical,major",
                     audit_watch_result: Any = "",
                     delivery_cooldown_s: Any = 0,
                     delivery_receipt: Any = "",
                     sender: Callable | None = None,
                     clock: Callable | None = None,
                     fetch: Callable | None = None,
                     now: float | None = None) -> dict[str, Any]:
    fetch = fetch or _fetch_json
    now = time.time() if now is None else now
    action = (action or "status").strip().lower()
    if action not in ACTIONS:
        return _bad(f"unknown action {action!r}; use "
                    + "|".join(ACTIONS))
    if action == "ask":
        parsed = parse_ask(text or query)
        if "ok" in parsed:
            return parsed
        merged = dict(parsed)
        merged.setdefault("fetch", fetch)
        merged.setdefault("now", now)
        # Plain words carry the journey; the watch/reroute
        # instants and caller-owned previous receipt travel
        # alongside ask as explicit parameters.
        for key, value in (
                ("depart_at", depart_at),
                ("depart_window_end", depart_window_end),
                ("previous", previous),
                ("watched_routes", watched_routes),
                ("watched_trips", watched_trips),
                ("cancelled_trips", cancelled_trips),
                ("cancelled_routes", cancelled_routes),
                ("cancelled_stops", cancelled_stops),
                ("alert_severities", alert_severities),
                ("alert_effects", alert_effects),
                ("watch_result", watch_result),
                ("delivery_channels", delivery_channels),
                ("delivery_targets", delivery_targets),
                ("deliver_events", deliver_events),
                ("prior_delivery", prior_delivery),
                ("delivery_receipts", delivery_receipts),
                ("delivery_audit_receipt",
                 delivery_audit_receipt),
                ("audit_result", audit_result),
                ("previous_audit_watch",
                 previous_audit_watch),
                ("audit_watch_receipt",
                 audit_watch_receipt),
                ("audit_watch_label", audit_watch_label),
                ("audit_watch_finding_severities",
                 audit_watch_finding_severities),
                ("audit_watch_result",
                 audit_watch_result),
                ("delivery_receipt", delivery_receipt)):
            if value and key not in merged:
                merged[key] = value
        if isinstance(authorize, bool) and authorize:
            merged.setdefault("authorize", True)
        elif not isinstance(authorize, bool):
            merged.setdefault("authorize", authorize)
        if quiet_events != "no_change":
            merged.setdefault("quiet_events", quiet_events)
        merged.setdefault("max_attempts", max_attempts)
        merged.setdefault("retry_base_s", retry_base_s)
        merged.setdefault("delivery_attempt",
                          delivery_attempt)
        merged.setdefault("audit_cooldown_s",
                          audit_cooldown_s)
        if audit_as_of_epoch is not None:
            merged.setdefault("audit_as_of_epoch",
                              audit_as_of_epoch)
        merged.setdefault("audit_watch_ack_rate_floor",
                          audit_watch_ack_rate_floor)
        merged.setdefault("audit_watch_ack_rate_drop",
                          audit_watch_ack_rate_drop)
        merged.setdefault(
            "audit_watch_dead_letter_growth",
            audit_watch_dead_letter_growth)
        merged.setdefault("delivery_cooldown_s",
                          delivery_cooldown_s)
        if sender is not None:
            merged.setdefault("sender", sender)
        if clock is not None:
            merged.setdefault("clock", clock)
        return route_place_chem(**merged)
    if action == "status":
        return {"ok": True, "action": "status",
                "actions": list(ACTIONS),
                "place_categories": sorted(_PLACE_CATEGORIES),
                "profiles": ["car", "foot", "bike"],
                "elements": len(ELEMENTS),
                "constants": sorted(CONSTANTS),
                "transit_modes": sorted(_TRANSIT_MODES),
                "alert_causes": sorted(_ALERT_CAUSES),
                "alert_effects": sorted(_ALERT_EFFECTS),
                "alert_severities": sorted(_ALERT_SEVERITIES),
                "caps": {"limit": MAX_LIMIT, "points": MAX_POINTS,
                         "radius_m": MAX_RADIUS_M,
                         "query_chars": MAX_QUERY,
                         "itineraries": MAX_ITINERARIES,
                         "contours": MAX_CONTOURS,
                         "minutes": MAX_MINUTES,
                         "grid": MAX_GRID,
                         "alert_stops_sampled":
                             MAX_ALERT_STOPS,
                         "vehicle_radius_m":
                             MAX_VEHICLE_RADIUS_M,
                         "vehicle_window_minutes":
                             MAX_VEHICLE_WINDOW_MIN,
                         "reroute_pool_itineraries":
                             MAX_ITINERARIES,
                         "disruption_entries_per_list":
                             MAX_DISRUPTION_ENTRIES,
                         "delay_threshold_s":
                             MAX_DELAY_THRESHOLD_S,
                         "watch_window_s":
                             MAX_WATCH_WINDOW_S,
                         "watch_threshold_minutes":
                             MAX_WATCH_THRESHOLD_MINUTES,
                         "watch_previous_chars":
                             MAX_WATCH_PREVIOUS_CHARS,
                         "watch_snapshot_entries":
                             MAX_WATCH_SNAPSHOT_ENTRIES,
                         "delivery_watch_chars":
                             MAX_DELIVERY_WATCH_CHARS,
                         "delivery_events":
                             MAX_DELIVERY_EVENTS,
                         "delivery_attempts":
                             MAX_DELIVERY_ATTEMPTS,
                         "delivery_retry_base_s":
                             MAX_DELIVERY_RETRY_BASE_S,
                         "delivery_target_chars":
                             MAX_DELIVERY_TARGET_CHARS,
                         "delivery_payload_chars":
                             dict(_DELIVERY_PAYLOAD_CAPS),
                         "audit_receipts":
                             MAX_AUDIT_RECEIPTS,
                         "audit_chars": MAX_AUDIT_CHARS,
                         "audit_cooldown_s":
                             MAX_AUDIT_COOLDOWN_S,
                         "audit_watch_findings":
                             MAX_AUDIT_WATCH_FINDINGS,
                         "audit_watch_dead_letter_growth":
                             MAX_AUDIT_WATCH_DEAD_GROWTH,
                         "audit_watch_label_chars":
                             MAX_AUDIT_WATCH_LABEL,
                         "audit_watch_delivery_cooldown_s":
                             MAX_AUDIT_WATCH_DELIVERY_COOLDOWN_S,
                         "audit_watch_delivery_audit_watch_"
                         "delivery_cooldown_s":
                             MAX_AWDAW_DELIVERY_COOLDOWN_S,
                         "audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_"
                         "cooldown_s":
                             MAX_AWDAWD_DELIVERY_COOLDOWN_S,
                         "audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_cooldown_s":
                             MAX_AWDAWDAWD_DELIVERY_COOLDOWN_S,
                         "audit_watch_delivery_audit_watch_"
                         "delivery_audit_watch_delivery_"
                         "audit_watch_delivery_audit_watch_"
                         "delivery_cooldown_s":
                             MAX_AWDAWDAWDAWD_DELIVERY_COOLDOWN_S},
                "watch_events": list(WATCH_EVENTS),
                "watch_delivery": _WATCH_DELIVERY,
                "delivery_channels": list(DELIVERY_CHANNELS),
                "delivery_proof_levels":
                    list(DELIVERY_PROOF_LEVELS),
                "delivery_seam":
                    "injected_sender_only_no_built_in_"
                    "sender_no_external_send_claimed",
                "delivery_audit_findings":
                    list(DELIVERY_AUDIT_FINDINGS),
                "delivery_audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send",
                "delivery_audit_watch_events":
                    list(AUDIT_WATCH_EVENTS),
                "delivery_audit_watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send",
                "delivery_audit_watch_delivery":
                    "injected_sender_only_no_built_in_"
                    "sender_endpoint_encode_only_named_"
                    "no_external_send_claimed",
                "delivery_audit_watch_delivery_audit_"
                "findings":
                    list(AUDIT_WATCH_DELIVERY_AUDIT_FINDINGS),
                "delivery_audit_watch_delivery_audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send_"
                    "mem_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_events":
                    list(
                        AUDIT_WATCH_DELIVERY_AUDIT_WATCH_EVENTS),
                "delivery_audit_watch_delivery_audit_"
                "watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send_mem_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery":
                    "injected_sender_only_no_built_in_"
                    "sender_endpoint_encode_only_named_"
                    "no_external_send_claimed",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_findings":
                    list(AWDAW_DELIVERY_AUDIT_FINDINGS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_events":
                    list(
                        AWDAW_DELIVERY_AUDIT_WATCH_EVENTS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send_mem_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery":
                    "injected_sender_only_no_built_in_"
                    "sender_endpoint_encode_only_named_"
                    "get_pure_read_no_external_send_"
                    "claimed",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send_"
                    "mem_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_findings":
                    list(AWDAWD_DELIVERY_AUDIT_FINDINGS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send_"
                    "mem_read_get_pure_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_events":
                    list(
                        AWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send_mem_read_get_pure_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery":
                    "injected_sender_only_no_built_in_"
                    "sender_endpoint_encode_only_named_"
                    "delivery_post_only_verify_get_pure_"
                    "read_no_external_send_claimed",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_findings":
                    list(
                        AWDAWDAWD_DELIVERY_AUDIT_FINDINGS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send_"
                    "mem_read_get_pure_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_events":
                    list(
                        AWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send_mem_read_get_pure_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_delivery":
                    "injected_sender_only_no_built_in_"
                    "sender_endpoint_encode_only_named_"
                    "sender_not_injected_rung_down_"
                    "delivery_post_only_verify_get_pure_"
                    "read_no_external_send_claimed",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_findings":
                    list(
                        AWDAWDAWDAWD_DELIVERY_AUDIT_FINDINGS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit":
                    "read_only_hash_chain_audit_"
                    "receipt_only_no_external_send_"
                    "mem_read_get_pure_read",
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch_events":
                    list(
                        AWDAWDAWDAWD_DELIVERY_AUDIT_WATCH_EVENTS),
                "delivery_audit_watch_delivery_audit_"
                "watch_delivery_audit_watch_delivery_"
                "audit_watch_delivery_audit_watch_"
                "delivery_audit_watch":
                    "caller_owned_previous_audit_state_"
                    "threshold_watch_receipt_only_"
                    "no_external_send_mem_read_get_pure_read",
                "provenance": {"organ": "route_place_chem",
                               "action": "status",
                               "retrieved_at": now}}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": dict(_SOURCES),
                "allowed_hosts": sorted(ALLOWED_HOSTS),
                "provenance": {"organ": "route_place_chem",
                               "action": "sources",
                               "retrieved_at": now}}
    if action == "transit_reroute_watch_delivery":
        return _transit_watch_delivery(
            watch_result, authorize, delivery_channels,
            delivery_targets, quiet_events, deliver_events,
            max_attempts, retry_base_s, delivery_attempt,
            prior_delivery, sender, clock, now)
    if action == "transit_reroute_watch_delivery_audit":
        return _transit_watch_delivery_audit(
            delivery_receipts, prior_delivery, watch_result,
            delivery_audit_receipt, audit_cooldown_s,
            audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_watch":
        return _transit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery":
        return _transit_watch_delivery_audit_watch_delivery(
            audit_watch_result, authorize,
            delivery_channels, delivery_targets,
            quiet_events, deliver_events, max_attempts,
            retry_base_s, delivery_attempt,
            delivery_cooldown_s, prior_delivery, sender,
            clock, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit":
        return _transit_watch_delivery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            audit_watch_result, delivery_audit_receipt,
            audit_cooldown_s, audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, audit_watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            audit_watch_result, authorize,
            delivery_channels, delivery_targets,
            quiet_events, deliver_events, max_attempts,
            retry_base_s, delivery_attempt,
            delivery_cooldown_s, prior_delivery, sender,
            clock, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_audit":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            audit_watch_result, delivery_audit_receipt,
            audit_cooldown_s, audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, audit_watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            audit_watch_result, authorize,
            delivery_channels, delivery_targets,
            quiet_events, deliver_events, max_attempts,
            retry_base_s, delivery_attempt,
            delivery_cooldown_s, prior_delivery, sender,
            clock, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            audit_watch_result, delivery_audit_receipt,
            audit_cooldown_s, audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, audit_watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_delivery":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            audit_watch_result, authorize,
            delivery_channels, delivery_targets,
            quiet_events, deliver_events, max_attempts,
            retry_base_s, delivery_attempt,
            delivery_cooldown_s, prior_delivery, sender,
            clock, now, delivery_receipt=delivery_receipt)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_" \
            "delivery_audit":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            audit_watch_result, delivery_audit_receipt,
            audit_cooldown_s, audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, audit_watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            audit_watch_result, authorize,
            delivery_channels, delivery_targets,
            quiet_events, deliver_events, max_attempts,
            retry_base_s, delivery_attempt,
            delivery_cooldown_s, prior_delivery, sender,
            clock, now, delivery_receipt=delivery_receipt)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            delivery_receipts, prior_delivery,
            audit_watch_result, delivery_audit_receipt,
            audit_cooldown_s, audit_as_of_epoch, now)
    if action == \
            "transit_reroute_watch_delivery_audit_" \
            "watch_delivery_audit_watch_delivery_" \
            "audit_watch_delivery_audit_watch_" \
            "delivery_audit_watch_delivery_audit_watch":
        return _transit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            audit_result, previous_audit_watch,
            audit_watch_receipt, delivery_receipts,
            prior_delivery, audit_watch_result,
            audit_cooldown_s, audit_as_of_epoch,
            audit_watch_label,
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities, now)
    lim = _int("limit", limit, 1, MAX_LIMIT)
    if isinstance(lim, dict):
        return lim
    try:
        if action == "geocode":
            q = _query_text("query", query)
            if isinstance(q, dict):
                return q
            return _geocode(q, lim, fetch, now)
        if action == "reverse":
            pt = _point(latitude, longitude)
            if isinstance(pt, dict):
                return pt
            zm = _int("zoom", zoom, 0, 18)
            if isinstance(zm, dict):
                return zm
            return _reverse(pt[0], pt[1], zm, fetch, now)
        if action == "places":
            pt = _point(latitude, longitude)
            if isinstance(pt, dict):
                return pt
            rad = _int("radius_m", radius_m, 50, MAX_RADIUS_M)
            if isinstance(rad, dict):
                return rad
            cat = (category or query or "").strip().lower() \
                .replace(" ", "_")
            return _places(cat, pt[0], pt[1], rad, lim, fetch, now)
        if action in ("route", "matrix", "nearest"):
            if action == "nearest":
                pt = _point(latitude, longitude)
                if isinstance(pt, dict):
                    return pt
                return _nearest(pt[0], pt[1], profile, fetch, now)
            if action == "matrix":
                org = _parse_points(origins)
                if isinstance(org, dict):
                    return org
                dst = _parse_points(destinations)
                if isinstance(dst, dict):
                    return dst
                return _matrix(org, dst, profile, fetch, now)
            if points:
                pts = _parse_points(points)
                if isinstance(pts, dict):
                    return pts
                if len(pts) < 2:
                    return _bad("route needs at least 2 points")
                return _route(pts, profile, fetch, now)
            # place-name route: geocode both ends first
            ends = []
            for label, name in (("origin", origin),
                                ("destination", destination)):
                q = _query_text(label, name)
                if isinstance(q, dict):
                    return q
                geo = _geocode(q, 1, fetch, now)
                if not geo["results"]:
                    return _rung(f"geocode found nothing for "
                                 f"{label} {q!r}")
                top = geo["results"][0]
                ends.append((top["latitude"], top["longitude"]))
            out = _route(ends, profile, fetch, now)
            if out.get("ok"):
                out["origin_name"] = origin
                out["destination_name"] = destination
            return out
        if action in ("transit_route", "transit_stops",
                      "transit_departures", "transit_alerts",
                      "transit_vehicles", "transit_trip",
                      "transit_reroute",
                      "transit_reroute_watch",
                      "isochrone", "reachable"):
            mode_list = _parse_modes(modes)
            if isinstance(mode_list, dict):
                return mode_list
            if action in ("transit_reroute",
                          "transit_reroute_watch") and not (
                    depart_at and str(depart_at).strip()):
                return _bad(
                    f"{action} depart_at is required "
                    "with a timezone (Z or +HH:MM); a "
                    "disruption decision needs an explicit "
                    "departure instant, not a defaulted now")
            depart = _parse_depart_at(depart_at, now)
            if isinstance(depart, dict):
                return depart
            if action in ("transit_route", "transit_reroute",
                          "transit_reroute_watch"):
                if lim > MAX_ITINERARIES:
                    return _bad(
                        f"{action} limit must be "
                        f"1..{MAX_ITINERARIES}, got {lim}")
                disruption = None
                if action in ("transit_reroute",
                              "transit_reroute_watch"):
                    disruption = {}
                    for name, value, chars, nws in (
                            ("cancelled_trips",
                             cancelled_trips, 300, True),
                            ("cancelled_routes",
                             cancelled_routes, 100, False),
                            ("cancelled_stops",
                             cancelled_stops, 200, False)):
                        parsed_list = _parse_csv_list(
                            name, value, chars, nws)
                        if isinstance(parsed_list, dict):
                            return parsed_list
                        disruption[name] = parsed_list
                    for name, value, vocab in (
                            ("alert_severities",
                             alert_severities,
                             _ALERT_SEVERITIES),
                            ("alert_effects", alert_effects,
                             _ALERT_EFFECTS)):
                        parsed_list = _parse_vocab_list(
                            name, value, vocab)
                        if isinstance(parsed_list, dict):
                            return parsed_list
                        disruption[name] = parsed_list
                    threshold = _int(
                        "delay_threshold_s",
                        delay_threshold_s, 0,
                        MAX_DELAY_THRESHOLD_S)
                    if isinstance(threshold, dict):
                        return threshold
                    disruption["delay_threshold_s"] = threshold
                    exclude = _parse_bool(
                        "exclude_disrupted",
                        exclude_disrupted, True)
                    if isinstance(exclude, dict):
                        return exclude
                    disruption["exclude_disrupted"] = exclude
                watch_spec = None
                watch_previous = None
                if action == "transit_reroute_watch":
                    window_end = None
                    if depart_window_end and str(
                            depart_window_end).strip():
                        window_end = _parse_watch_time(
                            "depart_window_end",
                            depart_window_end)
                        if isinstance(window_end, dict):
                            return window_end
                        span = _iso_to_epoch(window_end) \
                            - _iso_to_epoch(depart)
                        if span < 0:
                            return _bad(
                                "depart_window_end must not "
                                "precede depart_at")
                        if span > MAX_WATCH_WINDOW_S:
                            return _bad(
                                "depart window must be <= "
                                f"{MAX_WATCH_WINDOW_S // 3600}"
                                "h (refused, not clamped)")
                    watched = {}
                    for name, value, chars, nws in (
                            ("watched_routes",
                             watched_routes, 100, False),
                            ("watched_trips",
                             watched_trips, 300, True)):
                        parsed_list = _parse_csv_list(
                            name, value, chars, nws)
                        if isinstance(parsed_list, dict):
                            return parsed_list
                        watched[name] = parsed_list
                    delay_min = _int(
                        "watch_delay_minutes",
                        watch_delay_minutes, 0,
                        MAX_WATCH_THRESHOLD_MINUTES)
                    if isinstance(delay_min, dict):
                        return delay_min
                    slip_min = _int(
                        "arrival_slip_minutes",
                        arrival_slip_minutes, 0,
                        MAX_WATCH_THRESHOLD_MINUTES)
                    if isinstance(slip_min, dict):
                        return slip_min
                    severity = str(
                        alert_severity_threshold or ""
                    ).strip().upper().replace(" ", "_")
                    if severity not in _ALERT_SEVERITIES:
                        return _bad(
                            "unknown "
                            "alert_severity_threshold "
                            f"{severity!r}; vocabulary: "
                            + ",".join(
                                sorted(_ALERT_SEVERITIES)))
                    watch_previous = _parse_previous(previous)
                    if watch_previous[5] is not None:
                        return watch_previous[5]
                    watch_spec = {
                        "origin": origin,
                        "destination": destination,
                        "points": points or None,
                        "depart_at": depart,
                        "depart_window_end": window_end,
                        "modes": mode_list,
                        "limit": lim,
                        "disruption": disruption,
                        "thresholds": {
                            "watch_delay_minutes": delay_min,
                            "arrival_slip_minutes": slip_min,
                            "alert_severity_threshold":
                                severity},
                        "watched_routes":
                            watched["watched_routes"],
                        "watched_trips":
                            watched["watched_trips"]}
                if points:
                    pts = _parse_points(points)
                    if isinstance(pts, dict):
                        return pts
                    if len(pts) != 2:
                        return _bad(f"{action} points must "
                                    "be exactly 2 'lat,lon' "
                                    "entries")
                    if action == "transit_reroute_watch":
                        return _transit_reroute_watch(
                            pts[0], pts[1], origin,
                            destination, watch_spec,
                            watch_previous, fetch, now)
                    if action == "transit_reroute":
                        return _transit_reroute(
                            pts[0], pts[1], origin,
                            destination, depart, mode_list,
                            lim, disruption, fetch, now)
                    return _transit_route(
                        pts[0], pts[1], origin, destination,
                        depart, mode_list, lim, fetch, now)
                ends, names = [], []
                for label, name in (("origin", origin),
                                    ("destination",
                                     destination)):
                    q = _query_text(label, name)
                    if isinstance(q, dict):
                        return q
                    try:
                        found = _transit_geocode(q, fetch)
                    except Exception as exc:
                        if action == \
                                "transit_reroute_watch":
                            return _watch_finish(
                                watch_spec, watch_previous,
                                None,
                                "transit geocode rung "
                                f"failed for {label} "
                                f"{q!r}: {exc}", now)
                        raise
                    if found is None:
                        if action == \
                                "transit_reroute_watch":
                            return _watch_finish(
                                watch_spec, watch_previous,
                                None,
                                "transit geocode found "
                                f"nothing for {label} "
                                f"{q!r}", now)
                        return _rung(
                            f"transit geocode found nothing "
                            f"for {label} {q!r}")
                    ends.append((float(found["lat"]),
                                 float(found["lon"])))
                    names.append(found.get("name") or q)
                if action == "transit_reroute_watch":
                    return _transit_reroute_watch(
                        ends[0], ends[1], names[0], names[1],
                        watch_spec, watch_previous, fetch,
                        now)
                if action == "transit_reroute":
                    return _transit_reroute(
                        ends[0], ends[1], names[0], names[1],
                        depart, mode_list, lim, disruption,
                        fetch, now)
                return _transit_route(
                    ends[0], ends[1], names[0], names[1],
                    depart, mode_list, lim, fetch, now)
            if action == "transit_departures":
                sid = (stop_id or "").strip()
                sname = ""
                if sid:
                    if len(sid) > 200 or any(
                            ch.isspace() for ch in sid):
                        return _bad("stop_id must be <= 200 "
                                    "chars with no whitespace")
                else:
                    q = _query_text("query", query or text)
                    if isinstance(q, dict):
                        return q
                    found = _transit_geocode(
                        q, fetch, prefer_stop=True)
                    if found is None or not found.get("id"):
                        return _rung(
                            f"transit geocode found no stop "
                            f"for {q!r}")
                    sid = str(found["id"])
                    sname = found.get("name") or q
                return _transit_departures(
                    sid, sname, depart, mode_list, lim,
                    fetch, now)
            if action == "transit_trip":
                tid = (trip_id or query or text or "").strip()
                if not tid or len(tid) > 300 or any(
                        ch.isspace() for ch in tid):
                    return _bad("trip_id must be 1..300 chars "
                                "with no whitespace")
                return _transit_trip(tid, fetch, now)
            if action == "transit_alerts":
                rname = (route_name or "").strip()
                if len(rname) > 100:
                    return _bad("route_name must be <= 100 "
                                "chars")
                sid = (stop_id or "").strip()
                if sid:
                    if len(sid) > 200 or any(
                            ch.isspace() for ch in sid):
                        return _bad("stop_id must be <= 200 "
                                    "chars with no whitespace")
                    return _transit_alerts_stop(
                        sid, "", depart, rname, mode_list,
                        lim, fetch, now)
                if latitude is not None or \
                        longitude is not None:
                    pt = _point(latitude, longitude)
                    if isinstance(pt, dict):
                        return pt
                    rad = _int("radius_m", radius_m, 50,
                               5000)
                    if isinstance(rad, dict):
                        return rad
                    return _transit_alerts_area(
                        pt[0], pt[1], rad, depart, rname,
                        mode_list, lim, fetch, now)
                q = _query_text("query", query or text)
                if isinstance(q, dict):
                    return q
                found = _transit_geocode(
                    q, fetch, prefer_stop=True)
                if found is None or not found.get("id"):
                    return _rung(
                        f"transit geocode found no stop "
                        f"for {q!r}")
                return _transit_alerts_stop(
                    str(found["id"]),
                    found.get("name") or q, depart, rname,
                    mode_list, lim, fetch, now)
            if action == "transit_vehicles":
                if latitude is None and longitude is None \
                        and (query or text):
                    q = _query_text("query", query or text)
                    if isinstance(q, dict):
                        return q
                    geo = _geocode(q, 1, fetch, now)
                    if not geo["results"]:
                        return _rung(
                            f"geocode found nothing for {q!r}")
                    top = geo["results"][0]
                    latitude, longitude = (
                        top["latitude"], top["longitude"])
                pt = _point(latitude, longitude)
                if isinstance(pt, dict):
                    return pt
                rad = _int("radius_m", radius_m, 50,
                           MAX_VEHICLE_RADIUS_M)
                if isinstance(rad, dict):
                    return rad
                window = _int("minutes", minutes, 1,
                              MAX_VEHICLE_WINDOW_MIN)
                if isinstance(window, dict):
                    return window
                return _transit_vehicles(
                    pt[0], pt[1], rad, depart, window,
                    mode_list, lim, fetch, now)
            # point-based actions; query name geocodes first
            if latitude is None and longitude is None \
                    and (query or text):
                q = _query_text("query", query or text)
                if isinstance(q, dict):
                    return q
                geo = _geocode(q, 1, fetch, now)
                if not geo["results"]:
                    return _rung(f"geocode found nothing "
                                 f"for {q!r}")
                top = geo["results"][0]
                latitude, longitude = (top["latitude"],
                                       top["longitude"])
            pt = _point(latitude, longitude)
            if isinstance(pt, dict):
                return pt
            rad = _int("radius_m", radius_m, 50, MAX_RADIUS_M)
            if isinstance(rad, dict):
                return rad
            if action == "transit_stops":
                return _transit_stops(
                    pt[0], pt[1], rad, mode_list, lim,
                    fetch, now)
            if action == "isochrone":
                if rad < 100:
                    return _bad("isochrone radius_m must be "
                                "100..20000")
                contour_list = _parse_contours(contours)
                if isinstance(contour_list, dict):
                    return contour_list
                grid_n = _int("grid", grid, 5, MAX_GRID)
                if isinstance(grid_n, dict):
                    return grid_n
                if grid_n % 2 == 0:
                    return _bad("grid must be odd (5,7,9,11) "
                                "so a centre cell exists")
                return _isochrone(
                    pt[0], pt[1], profile, contour_list, rad,
                    grid_n, fetch, now)
            mins = _int("minutes", minutes, 1, MAX_MINUTES)
            if isinstance(mins, dict):
                return mins
            cat = (category or "").strip().lower() \
                .replace(" ", "_")
            if not cat:
                return _bad("reachable needs a places "
                            "category")
            return _reachable(cat, pt[0], pt[1], rad, mins,
                              profile, lim, fetch, now)
        if action == "element":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            return _element(q, now)
        if action == "compound":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            return _compound(q, fetch, now)
        if action == "formula":
            f = _query_text("formula", formula or query)
            if isinstance(f, dict):
                return f
            return _formula_search(f, lim, fetch, now)
        if action == "molar_mass":
            f = _query_text("formula", formula or query)
            if isinstance(f, dict):
                return f
            out = molar_mass_of(f)
            if "ok" in out:
                return out
            return {"ok": True, "action": "molar_mass",
                    "formula": f, **out,
                    "provenance": _prov("molar_mass", now)}
        if action == "constants":
            q = (query or text or "").strip().lower() \
                .replace(" ", "_")
            if not q:
                return {"ok": True, "action": "constants",
                        "constants": {k: dict(v) for k, v in
                                      sorted(CONSTANTS.items())},
                        "provenance": _prov("constants", now)}
            key = _CONSTANT_ALIASES.get(q, q)
            if key not in CONSTANTS:
                return _bad(f"unknown constant {q!r}; known: "
                            + ", ".join(sorted(CONSTANTS)))
            return {"ok": True, "action": "constants", "name": key,
                    **CONSTANTS[key],
                    "provenance": _prov("constants", now)}
        if action == "convert":
            if value is None or not from_unit or not to_unit:
                return _bad("convert needs value, from_unit, to_unit")
            out = _convert(value, from_unit, to_unit)
            if "ok" in out:
                return out
            return {"ok": True, "action": "convert", **out,
                    "provenance": _prov("convert", now)}
        if action == "brief":
            q = _query_text("query", query or text)
            if isinstance(q, dict):
                return q
            geo = _geocode(q, 1, fetch, now)
            if not geo["results"]:
                return _rung(f"geocode found nothing for {q!r}")
            top = geo["results"][0]
            pt = (top["latitude"], top["longitude"])
            parts: dict[str, Any] = {"geocode": top}
            failed = []
            for name, fn in (
                    ("nearest", lambda: _nearest(
                        pt[0], pt[1], profile, fetch, now)),
                    ("places", lambda: _places(
                        (category or "cafe").strip().lower()
                        .replace(" ", "_"),
                        pt[0], pt[1], 1000, 5, fetch, now))):
                try:
                    parts[name] = fn()
                    if not parts[name].get("ok"):
                        failed.append(name)
                except Exception as exc:  # rung down named
                    parts[name] = {"ok": False, "error": str(exc)}
                    failed.append(name)
            if destination:
                try:
                    parts["route"] = route_place_chem(
                        action="route", origin=q,
                        destination=destination, profile=profile,
                        fetch=fetch, now=now)
                    if not parts["route"].get("ok"):
                        failed.append("route")
                except Exception as exc:
                    parts["route"] = {"ok": False, "error": str(exc)}
                    failed.append("route")
            return {"ok": True, "action": "brief", "query": q,
                    "parts": parts, "failed_rungs_named": failed,
                    "provenance": _prov("brief", now)}
    except Exception as exc:  # rung failure named, never invented
        return _rung(f"{action} rung failed: {exc}")
    return _bad(f"unhandled action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "route_place_chem",
        description=(
            "Atlas-lab department: geocode/reverse/places "
            "(Nominatim/Overpass OSM), car/foot/bike routing, "
            "duration-distance matrix, nearest road (OSRM), "
            "public transit itineraries/stops/departures/"
            "alerts/vehicles/trip-updates/reroute/"
            "reroute-watch (caller-owned previous receipt, "
            "named change events, receipt-only delivery) + "
            "watch delivery seam (hash-verified watch events "
            "encoded per telegram/whatsapp/http/file, strict "
            "boolean authorization, injected sender only, "
            "dedupe + hash-chained ack/nack receipts, proof "
            "encoded!=handed_off!=received!=acked, no "
            "external send claimed) + delivery audit "
            "(read-only hash-chain recomputation over "
            "caller-owned delivery receipts, ack/nack/"
            "partial/retry/dead-letter completeness, "
            "dedupe/cooldown violations, fixture-as-live "
            "critical, closed finding vocabulary, hash "
            "receipt + verify, receipt-only) + delivery "
            "audit watch (one audit poll vs caller-owned "
            "previous audit-watch/audit receipt hash-"
            "verified strict, hashed spec thresholds, "
            "baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, verify re-derives, receipt-only, "
            "no external send) + audit-watch delivery "
            "seam (hash-verified audit-watch events "
            "encoded per telegram/whatsapp/http/file, "
            "strict boolean authorization, injected "
            "sender only, no built-in sender, dedupe/"
            "cooldown via caller-owned prior_delivery, "
            "hash-chained ack/nack receipts, bounded "
            "retry, partial/dead-letter named, fixture "
            "labelled never live, proof encoded!="
            "handed_off!=received!=acked) + audit-watch "
            "delivery audit (read-only hash-chain "
            "recomputation over caller-owned audit-watch "
            "delivery receipts, ack/nack/partial/retry/"
            "dead-letter completeness, dedupe/cooldown "
            "violations, fixture-as-live critical, closed "
            "finding vocabulary, hash receipt + verify, "
            "receipt-only, MEM_READ) + audit-watch "
            "delivery audit watch (one audit poll vs "
            "caller-owned previous watch/audit receipt "
            "hash-verified strict, hashed spec "
            "thresholds, baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, current audit supplied or "
            "derived, verify re-derives, receipt-only, "
            "MEM_READ, no external send) + audit-watch "
            "delivery audit-watch delivery seam (hash-"
            "verified audit-watch delivery audit-watch "
            "events encoded per telegram/whatsapp/http/"
            "file, strict boolean authorization, injected "
            "sender only, no built-in sender, dedupe/"
            "cooldown via caller-owned prior_delivery, "
            "hash-chained ack/nack receipts, bounded "
            "retry, partial/dead-letter named, fixture "
            "labelled never live, ack never fixed, proof "
            "encoded!=handed_off!=received!=acked) + "
            "audit-watch delivery audit-watch delivery "
            "audit (read-only hash-chain recomputation "
            "over caller-owned audit-watch delivery "
            "audit-watch delivery receipts, ack/nack/"
            "partial/retry/dead-letter completeness, "
            "dedupe/cooldown violations, fixture-as-live "
            "and ack-as-fixed critical, closed finding "
            "vocabulary, hash receipt + verify, "
            "receipt-only, MEM_READ, GET pure-read, no "
            "sender) + audit-watch delivery audit-watch "
            "delivery audit watch (one audit poll vs "
            "caller-owned previous watch/audit receipt "
            "hash-verified strict, hashed spec thresholds, "
            "baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, current audit supplied or derived, "
            "ack-claimed-fixed named, verify re-derives, "
            "receipt-only, MEM_READ, GET pure-read, no "
            "sender) + audit-watch delivery audit-watch "
            "delivery audit watch delivery seam (hash-"
            "verified PR #203 audit-watch events encoded "
            "per telegram/whatsapp/http/file, strict "
            "boolean authorization, injected sender only, "
            "no built-in sender, endpoint encode-only, "
            "GET pure-read / POST deliver, dedupe/"
            "cooldown via caller-owned prior_delivery, "
            "hash-chained ack/nack receipts, bounded "
            "retry injected clock, partial/dead-letter "
            "named, fixture labelled never live, ack "
            "never fixed, proof encoded!=handed_off!="
            "received!=acked) + "
            "audit-watch delivery audit-watch delivery "
            "audit watch delivery audit (read-only "
            "hash-chain recomputation over caller-owned "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery receipts, ack/nack/"
            "partial/retry/dead-letter completeness, "
            "dedupe/cooldown violations, fixture-as-live "
            "and ack-as-fixed critical, closed finding "
            "vocabulary, hash receipt + verify, "
            "receipt-only, MEM_READ, GET pure-read, no "
            "sender) + audit-watch delivery audit-watch "
            "delivery audit-watch delivery audit watch (one "
            "audit poll vs caller-owned previous watch/audit "
            "receipt hash-verified strict, hashed spec "
            "thresholds, baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, current audit supplied or derived, "
            "ack-claimed-fixed named, verify re-derives, "
            "receipt-only, MEM_READ, GET pure-read, no "
            "sender/scheduler/persistence) + audit-watch "
            "delivery audit-watch delivery audit-watch "
            "delivery audit-watch delivery seam (hash-"
            "verified PR #241 audit-watch events encoded "
            "per telegram/whatsapp/http/file, strict "
            "boolean authorization, injected sender only, "
            "no built-in sender, endpoint encode-only, "
            "delivery POST-only / verify GET pure-read, "
            "dedupe/cooldown via caller-owned "
            "prior_delivery, hash-chained ack/nack "
            "receipts, bounded retry injected clock, "
            "partial/dead-letter named, fixture labelled "
            "never live, ack never fixed, proof "
            "encoded!=handed_off!=received!=acked) + "
            "audit-watch "
            "delivery audit-watch delivery audit-watch "
            "delivery audit-watch delivery audit (read-"
            "only hash-chain recomputation over PR #257 "
            "delivery receipts, ack/nack/partial/retry/"
            "dead-letter completeness, dedupe/cooldown, "
            "fixture-as-live and ack-as-fixed critical, "
            "closed findings, hash receipt + verify, "
            "MEM_READ, GET pure-read, no sender) + "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit-watch delivery "
            "audit watch (one PR #271 audit poll vs "
            "caller-owned previous watch/audit receipt "
            "hash-verified strict, hashed thresholds, "
            "baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, current audit supplied or "
            "derived, ack-claimed-fixed named, verify "
            "re-derives, receipt-only, MEM_READ, GET "
            "pure-read, no sender/scheduler/persistence) + "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery seam (hash-verified "
            "PR #287 audit-watch events encoded per "
            "telegram/whatsapp/http/file, strict boolean "
            "authorization, injected sender only, no "
            "built-in sender, endpoint encode-only named "
            "sender_not_injected/rung_down, delivery "
            "POST-only / verify GET pure-read, "
            "dedupe/cooldown via caller-owned "
            "prior_delivery, hash-chained ack/nack/partial "
            "receipts, bounded retry injected clock, "
            "dead-letter named, fixture labelled never "
            "live, ack never fixed, proof "
            "encoded!=handed_off!=received!=acked, "
            "below-threshold movement carried) + "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit (read-only "
            "hash-chain recomputation over PR #303 "
            "delivery receipts, ack/nack/partial/retry/"
            "dead-letter completeness, dedupe/cooldown, "
            "sender-not-injected/rung-down/below-"
            "threshold-movement naming audited, "
            "fixture-as-live and ack-as-fixed critical, "
            "closed findings, hash receipt + verify, "
            "MEM_READ, GET pure-read, no sender) + "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit-watch delivery "
            "audit-watch delivery audit watch (one PR #320 "
            "audit poll vs caller-owned previous watch/audit "
            "receipt hash-verified strict, hashed thresholds, "
            "baseline/no_change/new_finding/"
            "finding_resolved/dead_letter_growth/"
            "ack_rate_drop/fixture_as_live/recovered/"
            "rung_down, current audit supplied or "
            "derived, movement/rung-down/sender-not-injected "
            "counts carried, ack-claimed-fixed named, verify "
            "re-derives, receipt-only, MEM_READ, GET "
            "pure-read, delivery POST-only, no sender/"
            "scheduler/persistence) "
            "(Transitous MOTIS "
            "GTFS+GTFS-RT, keyless; alerts composed from v6 "
            "stoptimes attachments, empty never proof none "
            "exist; vehicles are trip segments, not GPS), "
            "isochrone "
            "contours + reachable-places (sampled-grid local "
            "hull over OSRM table, honestly labelled), "
            "periodic table (118 elements), PubChem compounds + "
            "formula search, local molar-mass parser, CODATA/SI "
            "constants, unit conversion, place briefs, provenance "
            "on every row, rung-down named. Plain words: 'route "
            "from Lagos to Ibadan', 'pharmacies near 6.52, 3.38', "
            "'element iron', 'compound caffeine', 'molar mass of "
            "H2SO4', 'convert 5 miles to km', 'transit from "
            "Berlin Hauptbahnhof to Alexanderplatz', "
            "'departures from Alexanderplatz', 'alerts at "
            "Amsterdam Centraal', 'reroute from Berlin "
            "Hauptbahnhof to Alexanderplatz avoiding route "
            "S5', 'watch reroute from Berlin Hauptbahnhof "
            "to Alexanderplatz avoiding route S5', "
            "'deliver watch alerts to telegram', "
            "'audit watch delivery receipts', "
            "'watch delivery audit', "
            "'deliver audit watch alerts to telegram', "
            "'audit audit watch delivery receipts', "
            "'watch audit watch delivery audit', "
            "'deliver audit watch delivery audit watch "
            "alerts to telegram', "
            "'audit audit watch delivery audit watch "
            "delivery receipts', "
            "'watch audit watch delivery audit watch "
            "delivery audit', "
            "'deliver audit watch delivery audit watch "
            "delivery audit watch alerts to telegram', "
            "'audit audit watch delivery audit watch "
            "delivery audit watch delivery receipts', "
            "'watch audit watch delivery audit watch "
            "delivery audit watch delivery audit watch', "
            "'deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "alerts to telegram', "
            "'audit audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery receipts', "
            "'watch audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch', "
            "'deliver audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch alerts to telegram', "
            "'audit audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery receipts', "
            "'watch audit watch delivery audit watch "
            "delivery audit watch delivery audit watch "
            "delivery audit watch delivery audit', "
            "'vehicles near 52.52, "
            "13.405', 'isochrone "
            "15,30 minutes walk from 52.52, 13.405'. Actions: "
            "status|sources|geocode|reverse|places|route|"
            "matrix|nearest|transit_route|transit_stops|"
            "transit_departures|transit_alerts|"
            "transit_vehicles|transit_trip|"
            "transit_reroute|transit_reroute_watch|"
            "transit_reroute_watch_delivery|"
            "transit_reroute_watch_delivery_audit|"
            "transit_reroute_watch_delivery_audit_watch|"
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery|transit_reroute_watch_delivery_"
            "audit_watch_delivery_audit|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit|transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_delivery|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit|"
            "transit_reroute_watch_delivery_audit_"
            "watch_delivery_audit_watch_delivery_"
            "audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch|"
            "isochrone|"
            "reachable|element|"
            "compound|formula|molar_mass|constants|convert|"
            "brief|ask."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "geocode": Capability.NET_OUT,
            "reverse": Capability.NET_OUT,
            "places": Capability.NET_OUT,
            "route": Capability.NET_OUT,
            "matrix": Capability.NET_OUT,
            "nearest": Capability.NET_OUT,
            "transit_route": Capability.NET_OUT,
            "transit_stops": Capability.NET_OUT,
            "transit_departures": Capability.NET_OUT,
            "transit_alerts": Capability.NET_OUT,
            "transit_vehicles": Capability.NET_OUT,
            "transit_trip": Capability.NET_OUT,
            "transit_reroute": Capability.NET_OUT,
            "transit_reroute_watch": Capability.NET_OUT,
            "transit_reroute_watch_delivery":
                Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery": Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit": Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch": Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery":
                Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery": Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit": Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch": Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery":
                Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery":
                Capability.NET_OUT,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit":
                Capability.MEM_READ,
            "transit_reroute_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch_delivery_audit_watch_"
            "delivery_audit_watch":
                Capability.MEM_READ,
            "isochrone": Capability.NET_OUT,
            "reachable": Capability.NET_OUT,
            "element": Capability.MEM_READ,
            "compound": Capability.NET_OUT,
            "formula": Capability.NET_OUT,
            "molar_mass": Capability.MEM_READ,
            "constants": Capability.MEM_READ,
            "convert": Capability.MEM_READ,
            "brief": Capability.NET_OUT,
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "chem.formula"],
            "outputs": ["geo.place", "geo.route", "geo.matrix",
                        "geo.transit_itinerary",
                        "geo.transit_stop", "geo.departure",
                        "geo.transit_alert",
                        "geo.transit_vehicle",
                        "geo.transit_trip_update",
                        "geo.transit_reroute",
                        "geo.transit_reroute_watch",
                        "geo.transit_reroute_watch_delivery",
                        "geo.transit_reroute_watch_delivery_audit",
                        "geo.transit_reroute_watch_delivery_audit_watch",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_audit",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_audit",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit",
                        "geo.transit_reroute_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch_"
                        "delivery_audit_watch_delivery_"
                        "audit_watch_delivery_audit_watch",
                        "geo.isochrone", "geo.reachability",
                        "chem.element", "chem.compound",
                        "science.constant", "science.conversion"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|geocode|reverse|places|"
                      "route|matrix|nearest|transit_route|"
                      "transit_stops|transit_departures|"
                      "transit_alerts|transit_vehicles|"
                      "transit_trip|transit_reroute|"
                      "transit_reroute_watch|"
                      "transit_reroute_watch_delivery|"
                      "transit_reroute_watch_delivery_"
                      "audit|transit_reroute_watch_"
                      "delivery_audit_watch|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery|transit_reroute_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_audit|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit|"
                      "transit_reroute_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch_delivery_"
                      "audit_watch_delivery_audit_watch_"
                      "delivery_audit_watch|"
                      "isochrone|"
                      "reachable|"
                      "element|compound|"
                      "formula|molar_mass|constants|convert|"
                      "brief|ask",
            "query": "str — place/element/compound/constant (<=200)",
            "text": "str — plain words for ask",
            "latitude": "float — -90..90",
            "longitude": "float — -180..180",
            "category": "str — places category vocabulary",
            "radius_m": "int — places radius 50..20000",
            "limit": "int — page size 1..25",
            "profile": "str — car|foot|bike",
            "points": "str — route 'lat,lon;lat,lon' (2..8)",
            "origins": "str — matrix origins 'lat,lon;...' (<=8)",
            "destinations": "str — matrix destinations (<=8)",
            "origin": "str — route origin place name",
            "destination": "str — route destination place name",
            "formula": "str — molecular formula e.g. CuSO4·5H2O",
            "value": "float — convert value",
            "from_unit": "str — convert source unit",
            "to_unit": "str — convert target unit",
            "zoom": "int — reverse zoom 0..18",
            "depart_at": "str — ISO8601 with timezone, transit",
            "stop_id": "str — Transitous stop id, departures",
            "minutes": "int — reachable window 1..120",
            "contours": "str — isochrone minutes '15,30' (<=4)",
            "modes": "str — transit modes 'BUS,TRAM' vocabulary",
            "grid": "int — isochrone grid 5|7|9|11",
            "route_name": "str — alerts route filter e.g. S5",
            "trip_id": "str — Transitous trip id, transit_trip",
            "cancelled_trips": "str — csv trip ids to exclude, "
                      "transit_reroute",
            "cancelled_routes": "str — csv route names/ids to exclude, "
                      "transit_reroute",
            "cancelled_stops": "str — csv stop ids/names to exclude, "
                      "transit_reroute",
            "delay_threshold_s": "int — delay risk threshold 0..7200, "
                      "transit_reroute",
            "alert_severities": "str — csv severity filter vocabulary, "
                      "transit_reroute",
            "alert_effects": "str — csv effect filter vocabulary, "
                      "transit_reroute",
            "exclude_disrupted": "bool — exclude hard-disrupted (default true) or penalise, "
                      "transit_reroute",
            "depart_window_end": "str — ISO8601 with timezone, "
                      "watch depart window end (<=48h span)",
            "watched_routes": "str — csv route names/ids watched "
                      "for cancellation, transit_reroute_watch",
            "watched_trips": "str — csv trip ids watched for "
                      "cancellation, transit_reroute_watch",
            "watch_delay_minutes": "int — best-delay breach "
                      "threshold 0..1440 (default 10), watch",
            "arrival_slip_minutes": "int — best-arrival slip "
                      "threshold 0..1440 (default 5), watch",
            "alert_severity_threshold": "str — severity "
                      "vocabulary floor for new_alert "
                      "(default WARNING), watch",
            "previous": "str — JSON watch receipt/snapshot or "
                      "transit_reroute result, caller-owned, "
                      "transit_reroute_watch",
            "watch_result": "str — JSON transit_reroute_watch "
                      "result or receipt, hash-verified, "
                      "transit_reroute_watch_delivery",
            "authorize": "bool — strict boolean authorizing "
                      "sender handoff (default false: "
                      "encode only), delivery",
            "delivery_channels": "str — csv allowlist "
                      "telegram,whatsapp,http,file, delivery",
            "delivery_targets": "str — JSON object mapping "
                      "channel to target (no credentials), "
                      "delivery",
            "quiet_events": "str — csv watch events "
                      "suppressed receipted (default "
                      "no_change), delivery",
            "deliver_events": "str — csv watch events to "
                      "deliver (default all non-quiet), "
                      "delivery",
            "max_attempts": "int — retry budget 1..5 "
                      "(default 3), delivery",
            "retry_base_s": "int — retry backoff base "
                      "1..3600s (default 60), delivery",
            "delivery_attempt": "int — this attempt number "
                      "1..max_attempts, delivery",
            "prior_delivery": "str — JSON prior delivery "
                      "result/receipt(s), caller-owned "
                      "dedupe + hash chain, delivery/audit",
            "delivery_receipts": "str — JSON delivery "
                      "result(s)/receipt(s) to audit "
                      "(<=50), delivery audit",
            "delivery_audit_receipt": "str — JSON prior "
                      "audit receipt to verify, delivery "
                      "audit",
            "audit_cooldown_s": "int — per channel+target "
                      "handoff cooldown 0..86400s "
                      "(default 0 = disabled named), audit",
            "audit_as_of_epoch": "float — audit as-of "
                      "epoch for retry-overdue/future "
                      "checks (default now), audit",
            "audit_result": "str — JSON current delivery "
                      "audit result/receipt, hash-verified, "
                      "audit watch",
            "previous_audit_watch": "str — JSON caller-"
                      "owned previous audit-watch receipt/"
                      "result or audit receipt/result, "
                      "hash-verified strict, audit watch",
            "audit_watch_receipt": "str — JSON audit-"
                      "watch receipt to verify by "
                      "re-deriving, audit watch",
            "audit_watch_label": "str — spec label "
                      "(<=80 chars), audit watch",
            "audit_watch_ack_rate_floor": "float — ack "
                      "rate floor 0..1 (0 = disabled "
                      "named, default 0), audit watch",
            "audit_watch_ack_rate_drop": "float — ack "
                      "rate drop threshold 0..1 "
                      "(default 0.2), audit watch",
            "audit_watch_dead_letter_growth": "int — "
                      "dead-letter growth threshold "
                      "1..1000 (default 1), audit watch",
            "audit_watch_finding_severities": "str — csv "
                      "subset critical,major,info firing "
                      "new_finding (default "
                      "critical,major), audit watch",
            "audit_watch_result": "str — JSON audit-"
                      "watch result/receipt, hash-"
                      "verified, audit-watch delivery",
            "delivery_cooldown_s": "int — per dedupe-"
                      "key redelivery cooldown 0..86400s "
                      "(default 0 = dedupe permanent "
                      "named), audit-watch delivery",
            "delivery_receipt": "str — JSON delivery "
                      "receipt to verify hash-only "
                      "(GET pure-read, no sender), "
                      "audit-watch delivery",
        },
        examples=["route from Lagos to Ibadan",
                  "pharmacies near 6.52, 3.38",
                  "where is Lekki Phase 1",
                  "element iron",
                  "compound caffeine",
                  "molar mass of H2SO4",
                  "convert 5 miles to km",
                  "transit from Berlin Hauptbahnhof to "
                  "Alexanderplatz",
                  "departures from Alexanderplatz",
                  "alerts at Amsterdam Centraal",
                  "reroute from Berlin Hauptbahnhof to "
                  "Alexanderplatz avoiding route S5",
                  "watch reroute from Berlin Hauptbahnhof "
                  "to Alexanderplatz avoiding route S5",
                  "deliver watch alerts to telegram",
                  "audit watch delivery receipts",
                  "watch delivery audit",
                  "deliver audit watch alerts to "
                  "telegram",
                  "audit audit watch delivery receipts",
                  "watch audit watch delivery audit",
                  "vehicles near 52.52, 13.405",
                  "isochrone 15,30 minutes walk from "
                  "52.52, 13.405",
                  "pharmacies within 15 minutes walk from "
                  "6.52, 3.38"],
    )
    def route_place_chem_tool(
            action: str = "status", query: str = "", text: str = "",
            latitude: Any = None, longitude: Any = None,
            category: str = "", radius_m: Any = 2000,
            limit: Any = 10, profile: str = "car", points: str = "",
            origins: str = "", destinations: str = "",
            origin: str = "", destination: str = "",
            formula: str = "", value: Any = None,
            from_unit: str = "", to_unit: str = "",
            zoom: Any = 14, depart_at: str = "",
            stop_id: str = "", minutes: Any = 15,
            contours: str = "", modes: str = "",
            grid: Any = 9, route_name: str = "",
            trip_id: str = "",
            cancelled_trips: Any = "",
            cancelled_routes: Any = "",
            cancelled_stops: Any = "",
            delay_threshold_s: Any = 300,
            alert_severities: Any = "",
            alert_effects: Any = "",
            exclude_disrupted: Any = True,
            depart_window_end: str = "",
            watched_routes: Any = "",
            watched_trips: Any = "",
            watch_delay_minutes: Any = 10,
            arrival_slip_minutes: Any = 5,
            alert_severity_threshold: str = "WARNING",
            previous: Any = "",
            watch_result: Any = "",
            authorize: Any = False,
            delivery_channels: Any = "",
            delivery_targets: Any = "",
            quiet_events: Any = "no_change",
            deliver_events: Any = "",
            max_attempts: Any = 3,
            retry_base_s: Any = 60,
            delivery_attempt: Any = 1,
            prior_delivery: Any = "",
            delivery_receipts: Any = "",
            delivery_audit_receipt: Any = "",
            audit_cooldown_s: Any = 0,
            audit_as_of_epoch: Any = None,
            audit_result: Any = "",
            previous_audit_watch: Any = "",
            audit_watch_receipt: Any = "",
            audit_watch_label: Any = "",
            audit_watch_ack_rate_floor: Any = 0,
            audit_watch_ack_rate_drop: Any = 0.2,
            audit_watch_dead_letter_growth: Any = 1,
            audit_watch_finding_severities: Any =
            "critical,major",
            audit_watch_result: Any = "",
            delivery_cooldown_s: Any = 0,
            delivery_receipt: Any = ""
            ) -> dict[str, Any]:
        return route_place_chem(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude,
            category=category, radius_m=radius_m, limit=limit,
            profile=profile, points=points, origins=origins,
            destinations=destinations, origin=origin,
            destination=destination, formula=formula, value=value,
            from_unit=from_unit, to_unit=to_unit, zoom=zoom,
            depart_at=depart_at, stop_id=stop_id,
            minutes=minutes, contours=contours, modes=modes,
            grid=grid, route_name=route_name,
            trip_id=trip_id,
            cancelled_trips=cancelled_trips,
            cancelled_routes=cancelled_routes,
            cancelled_stops=cancelled_stops,
            delay_threshold_s=delay_threshold_s,
            alert_severities=alert_severities,
            alert_effects=alert_effects,
            exclude_disrupted=exclude_disrupted,
            depart_window_end=depart_window_end,
            watched_routes=watched_routes,
            watched_trips=watched_trips,
            watch_delay_minutes=watch_delay_minutes,
            arrival_slip_minutes=arrival_slip_minutes,
            alert_severity_threshold=
                alert_severity_threshold,
            previous=previous,
            watch_result=watch_result,
            authorize=authorize,
            delivery_channels=delivery_channels,
            delivery_targets=delivery_targets,
            quiet_events=quiet_events,
            deliver_events=deliver_events,
            max_attempts=max_attempts,
            retry_base_s=retry_base_s,
            delivery_attempt=delivery_attempt,
            prior_delivery=prior_delivery,
            delivery_receipts=delivery_receipts,
            delivery_audit_receipt=delivery_audit_receipt,
            audit_cooldown_s=audit_cooldown_s,
            audit_as_of_epoch=audit_as_of_epoch,
            audit_result=audit_result,
            previous_audit_watch=previous_audit_watch,
            audit_watch_receipt=audit_watch_receipt,
            audit_watch_label=audit_watch_label,
            audit_watch_ack_rate_floor=
            audit_watch_ack_rate_floor,
            audit_watch_ack_rate_drop=
            audit_watch_ack_rate_drop,
            audit_watch_dead_letter_growth=
            audit_watch_dead_letter_growth,
            audit_watch_finding_severities=
            audit_watch_finding_severities,
            audit_watch_result=audit_watch_result,
            delivery_cooldown_s=delivery_cooldown_s,
            delivery_receipt=delivery_receipt)
